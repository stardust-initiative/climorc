# =============================================================================
# CESM AMI Builder for AWS ParallelCluster
# =============================================================================
# This Packer template builds a custom AMI based on the official AWS
# ParallelCluster Ubuntu 22.04 base image with CESM dependencies installed.
#
# Build command:
#   packer init cesm-slurm.pkr.hcl
#   packer build -var 'aws_region=<region>' cesm-slurm.pkr.hcl
# =============================================================================

packer {
  required_plugins {
    amazon = {
      version = ">= 1.2.0"
      source  = "github.com/hashicorp/amazon"
    }
  }
}

# -----------------------------------------------------------------------------
# Variables
# -----------------------------------------------------------------------------

variable "aws_region" {
  type        = string
  description = "AWS region to build the AMI in (required; `climorc aws image build` passes it)"
}

variable "parallelcluster_version" {
  type        = string
  default     = "3.14.1"
  description = "ParallelCluster version (used for base AMI filter). MUST match the version of the ParallelCluster API stack that deployed clusters use, or cluster creation fails with 'This AMI was created with X, but is trying to be used with Y'. Pin to a specific minor (not just '3.14') so a new ParallelCluster minor release doesn't silently break new AMI builds."
}

variable "instance_type" {
  type        = string
  default     = "c5.2xlarge"
  description = "Instance type for building the AMI"
}

variable "ami_name_prefix" {
  type        = string
  default     = "cesm-parallelcluster"
  description = "Prefix for the AMI name"
}

variable "vpc_id" {
  type        = string
  default     = ""
  description = "VPC ID to launch the build instance in (optional)"
}

variable "subnet_id" {
  type        = string
  default     = ""
  description = "Subnet ID to launch the build instance in (optional)"
}

variable "enable_observability" {
  type        = bool
  default     = true
  description = "Install observability tools (OTel Collector, slurm-exporter, GPTL parser)"
}

# -----------------------------------------------------------------------------
# Local Variables
# -----------------------------------------------------------------------------

locals {
  timestamp = formatdate("YYYYMMDD-hhmmss", timestamp())
  ami_name  = "${var.ami_name_prefix}-${var.parallelcluster_version}-${local.timestamp}"

  common_tags = {
    Name        = local.ami_name
    Environment = "hpc"
    Purpose     = "cesm"
    Project     = "cesm-hpc"
    Component   = "image"
    BuildDate   = local.timestamp
    ManagedBy   = "packer"
  }
}

# -----------------------------------------------------------------------------
# Source: AWS ParallelCluster Base AMI
# -----------------------------------------------------------------------------

source "amazon-ebs" "cesm" {
  ami_name        = local.ami_name
  ami_description = "CESM-ready AMI based on ParallelCluster ${var.parallelcluster_version} Ubuntu 22.04"
  instance_type   = var.instance_type
  region          = var.aws_region

  # Find the latest official ParallelCluster Ubuntu 22.04 base AMI
  source_ami_filter {
    filters = {
      # Official ParallelCluster AMI naming pattern for Ubuntu 22.04
      name                = "aws-parallelcluster-${var.parallelcluster_version}*-ubuntu-2204-lts-hvm-x86_64*"
      root-device-type    = "ebs"
      virtualization-type = "hvm"
      architecture        = "x86_64"
    }
    owners      = ["amazon"]
    most_recent = true
  }

  # Network configuration (optional - uses default VPC if not specified)
  vpc_id                      = var.vpc_id != "" ? var.vpc_id : null
  subnet_id                   = var.subnet_id != "" ? var.subnet_id : null
  associate_public_ip_address = true

  # SSH configuration
  ssh_username = "ubuntu"

  # EBS configuration for the root volume (Ubuntu uses /dev/sda1)
  launch_block_device_mappings {
    device_name           = "/dev/sda1"
    volume_size           = 100
    volume_type           = "gp3"
    iops                  = 3000
    throughput            = 125
    delete_on_termination = true
  }

  # AMI configuration
  ena_support   = true
  sriov_support = true

  # Tags
  tags          = local.common_tags
  snapshot_tags = local.common_tags

  run_tags = merge(local.common_tags, {
    Name = "packer-build-${local.ami_name}"
  })
}

# -----------------------------------------------------------------------------
# Build Configuration
# -----------------------------------------------------------------------------

build {
  name    = "cesm-ami"
  sources = ["source.amazon-ebs.cesm"]

  # -------------------------------------------------------------------------
  # Phase 1: System Updates and Base Dependencies
  # -------------------------------------------------------------------------

  # Phase 1a: system upgrade. A full upgrade can pull a new kernel whose
  # initramfs regeneration briefly drops the SSH connection — tolerate that
  # disconnect so the build doesn't fail; Packer reconnects for Phase 1b.
  provisioner "shell" {
    expect_disconnect = true
    inline = [
      "echo '=== Phase 1a: System Upgrade ==='",
      "cloud-init status --wait || true",
      "sudo apt-get update",
      "sudo DEBIAN_FRONTEND=noninteractive apt-get -y --fix-missing upgrade || true",
    ]
  }

  provisioner "shell" {
    # Wait for any dpkg lock held by the upgrade's background triggers to clear
    # before installing (the reconnect can land before triggers finish).
    pause_before = "20s"
    inline = [
      "echo '=== Phase 1b: Base Dependencies ==='",

      # Wait for cloud-init to complete
      "cloud-init status --wait || true",
      "while sudo fuser /var/lib/dpkg/lock-frontend >/dev/null 2>&1; do echo 'waiting for dpkg lock...'; sleep 5; done",
      "sudo apt-get update",

      # Install base system dependencies required for CESM
      "sudo DEBIAN_FRONTEND=noninteractive apt-get install -y \\",
      "  csh tcsh \\",
      "  perl libxml-libxml-perl \\",
      "  make cmake autoconf automake libtool \\",
      "  git subversion wget curl \\",
      "  zlib1g-dev libbz2-dev \\",
      "  libcurl4-openssl-dev libssl-dev \\",
      "  python3 python3-pip python3-dev \\",
      "  environment-modules \\",
      "  gfortran gcc g++ \\",
      "  libopenblas-dev liblapack-dev \\",
      "  acl \\", # setfacl/getfacl for multi-user default ACLs on /shared/cesm (issue #95)
      "  s3fs",   # For mounting S3 output bucket

      # Install Python packages needed for CESM case management
      "sudo pip3 install lxml numpy",

      # Create python symlink (Ubuntu 22.04 only has python3)
      "sudo ln -sf /usr/bin/python3 /usr/bin/python"
    ]
  }

  # -------------------------------------------------------------------------
  # Phase 2: Install CESM Scientific Libraries
  # -------------------------------------------------------------------------

  # Upload the installation script (cloud-agnostic, from common/)
  provisioner "file" {
    source      = "${path.root}/../../../shared/bakery/install_cesm_deps.sh"
    destination = "/tmp/install_cesm_deps.sh"
  }

  # Execute the CESM dependencies installation script
  provisioner "shell" {
    inline = [
      "echo '=== Phase 2: Installing CESM Scientific Libraries ==='",
      "chmod +x /tmp/install_cesm_deps.sh",
      "sudo /tmp/install_cesm_deps.sh",
      "rm -f /tmp/install_cesm_deps.sh"
    ]
    # Allow longer timeout for library compilation
    timeout = "60m"
  }

  # -------------------------------------------------------------------------
  # Phase 3: Configure Environment
  # -------------------------------------------------------------------------

  provisioner "shell" {
    inline = [
      "echo '=== Phase 3: Configuring Environment ==='",

      # Create CESM-specific environment module
      "sudo mkdir -p /usr/share/modules/modulefiles/cesm",

      # Create modulefile for CESM 2.1.5 environment
      "sudo tee /usr/share/modules/modulefiles/cesm/2.1.5 > /dev/null << 'MODULEFILE'",
      "#%Module1.0",
      "##",
      "## CESM 2.1.5 Environment Module for AWS ParallelCluster",
      "##",
      "",
      "proc ModulesHelp { } {",
      "    puts stderr \"Sets up environment for CESM 2.1.5 on AWS ParallelCluster\"",
      "}",
      "",
      "module-whatis \"CESM 2.1.5 environment with EFA support\"",
      "",
      "# Compiler and MPI (use ParallelCluster defaults)",
      "if { [module-info mode load] } {",
      "    module load openmpi",
      "}",
      "",
      "# CESM paths (matching GCP structure)",
      "setenv CESM_ROOT /shared/cesm/CESM2.1.5",
      "setenv CESM_INPUT_ROOT /shared/cesm/inputdata",
      "",
      "# CESM library paths",
      "setenv CESM_NETCDF /opt/cesm/netcdf",
      "setenv CESM_PNETCDF /opt/cesm/pnetcdf",
      "setenv NETCDF_PATH /opt/cesm/netcdf",
      "setenv PNETCDF_PATH /opt/cesm/pnetcdf",
      "setenv HDF5_PATH /opt/cesm/hdf5",
      "",
      "# Add to paths (nested path matches GCP: ~/CESM/CESM2.1.5/CESM2.1.5/cime/scripts)",
      "prepend-path PATH /shared/cesm/CESM2.1.5/CESM2.1.5/cime/scripts",
      "prepend-path PATH /opt/cesm/netcdf/bin",
      "prepend-path LD_LIBRARY_PATH /opt/cesm/netcdf/lib",
      "prepend-path LD_LIBRARY_PATH /opt/cesm/pnetcdf/lib",
      "prepend-path LD_LIBRARY_PATH /opt/cesm/hdf5/lib",
      "prepend-path LD_LIBRARY_PATH /opt/amazon/efa/lib64",
      "",
      "# MPI tuning for EFA",
      "setenv OMPI_MCA_mtl ofi",
      "setenv OMPI_MCA_btl ^openib,tcp",
      "setenv FI_PROVIDER efa",
      "setenv FI_EFA_USE_DEVICE_RDMA 1",
      "setenv FI_MR_CACHE_MAX_COUNT 0",
      "setenv OMPI_MCA_hwloc_base_binding_policy core",
      "",
      "# Stack size",
      "setenv OMP_STACKSIZE 256M",
      "MODULEFILE",

      # Create a default symlink
      "sudo ln -sf /usr/share/modules/modulefiles/cesm/2.1.5 /usr/share/modules/modulefiles/cesm/default",

      # Verify the modulefile was created (source modules init first)
      "source /etc/profile.d/modules.sh && module avail cesm || echo 'Module verification skipped (will work at runtime)'",

      # Create profile.d script for auto-loading CESM environment on login
      "sudo tee /etc/profile.d/z-cesm.sh > /dev/null << 'PROFILE'",
      "# CESM environment setup (auto-loaded on login)",
      "export LD_LIBRARY_PATH=\"/opt/amazon/openmpi/lib:/opt/cesm/netcdf/lib:/opt/cesm/hdf5/lib:/opt/cesm/pnetcdf/lib:/opt/amazon/efa/lib64:$${LD_LIBRARY_PATH}\"",
      "export PATH=\"/opt/cesm/netcdf/bin:/shared/cesm/CESM2.1.5/CESM2.1.5/cime/scripts:$${PATH}\"",
      "export CESM_ROOT=/shared/cesm/CESM2.1.5",
      "export CESM_INPUT_ROOT=/shared/cesm/inputdata",
      "PROFILE",
      "sudo chmod 644 /etc/profile.d/z-cesm.sh"
    ]
  }

  # -------------------------------------------------------------------------
  # Phase 3b: Install Bootstrap Scripts (init_cesm.sh + setup_cesm.sh)
  # -------------------------------------------------------------------------
  # init_cesm.sh (the stub boot) and setup_cesm.sh (the CESM installer it
  # invokes) are baked from the canonical shared/scripts/ sources, matching
  # the GCP bakery. Baking setup_cesm.sh means a stub boot needs no
  # script-mirror download; the Ansible config layer installs everything else
  # after the cluster is up. ParallelCluster OnNodeConfigured runs the S3 copy
  # of init_cesm.sh (same file, uploaded by Terraform); this baked copy is the
  # manual-rerun fallback and must stay identical, so source it from the repo
  # rather than duplicating it as a heredoc.

  provisioner "file" {
    source      = "${path.root}/../../../shared/scripts/init_cesm.sh"
    destination = "/tmp/init_cesm.sh"
  }

  provisioner "file" {
    source      = "${path.root}/../../../shared/scripts/setup_cesm.sh"
    destination = "/tmp/setup_cesm.sh"
  }

  provisioner "shell" {
    inline = [
      "echo '=== Phase 3b: Installing Bootstrap Scripts ==='",
      "sudo mkdir -p /opt/cesm/setup",
      "sudo install -m 755 /tmp/init_cesm.sh /opt/cesm/setup/init_cesm.sh",
      "sudo install -m 755 /tmp/setup_cesm.sh /opt/cesm/setup/setup_cesm.sh",
      "rm -f /tmp/init_cesm.sh /tmp/setup_cesm.sh",
      "echo 'Bootstrap scripts installed to /opt/cesm/setup/'"
    ]
  }

  # -------------------------------------------------------------------------
  # Phase 3c: Install Observability Tools
  # -------------------------------------------------------------------------
  # OTel Collector (metric/log shipper), prometheus-slurm-exporter, GPTL parser

  provisioner "file" {
    source      = "provision/install_observability.sh"
    destination = "/tmp/install_observability.sh"
  }

  provisioner "shell" {
    inline = [
      var.enable_observability ? "echo '=== Phase 3c: Installing Darshan ===' && sudo bash /tmp/install_observability.sh" : "echo '=== Phase 3c: Skipping Darshan (observability disabled) ==='",
      "rm -f /tmp/install_observability.sh"
    ]
  }

  # -------------------------------------------------------------------------
  # Phase 4: Validation
  # -------------------------------------------------------------------------

  provisioner "shell" {
    inline = [
      "echo '=== Phase 4: Validation ==='",

      # Verify libraries are installed
      "echo 'Checking NetCDF installation...'",
      "ls -la /opt/cesm/netcdf/lib/libnetcdf* || echo 'WARNING: NetCDF not found'",

      "echo 'Checking HDF5 installation...'",
      "ls -la /opt/cesm/hdf5/lib/libhdf5* || echo 'WARNING: HDF5 not found'",

      "echo 'Checking PnetCDF installation...'",
      "ls -la /opt/cesm/pnetcdf/lib/libpnetcdf* || echo 'WARNING: PnetCDF not found'",

      # Test nf-config
      "echo 'Testing nf-config...'",
      "/opt/cesm/netcdf/bin/nf-config --all || echo 'WARNING: nf-config failed'",

      # Check EFA support
      "echo 'Checking EFA driver...'",
      "fi_info -p efa || echo 'EFA info not available (normal during build)'",

      # Verify CESM bootstrap script (other scripts download from S3 at boot)
      "echo 'Checking CESM bootstrap script...'",
      "test -x /opt/cesm/setup/init_cesm.sh && echo 'init_cesm.sh: OK' || echo 'WARNING: init_cesm.sh not found or not executable'",
      "test -x /opt/cesm/setup/setup_cesm.sh && echo 'setup_cesm.sh: OK' || echo 'WARNING: setup_cesm.sh not found or not executable'",

      # Check modulefile
      "echo 'Checking CESM modulefile...'",
      "test -f /usr/share/modules/modulefiles/cesm/2.1.5 && echo 'cesm/2.1.5 modulefile: OK' || echo 'WARNING: CESM modulefile not found'"
    ]
  }

  # -------------------------------------------------------------------------
  # Phase 5: ParallelCluster AMI Cleanup (CRITICAL)
  # -------------------------------------------------------------------------

  # Upload the cleanup script
  provisioner "file" {
    source      = "${path.root}/provision/ami_cleanup.sh"
    destination = "/tmp/ami_cleanup.sh"
  }

  # Execute the cleanup - THIS MUST BE THE LAST STEP
  provisioner "shell" {
    inline = [
      "echo '=== Phase 5: ParallelCluster AMI Cleanup ==='",
      "chmod +x /tmp/ami_cleanup.sh",
      "sudo /tmp/ami_cleanup.sh",
      "rm -f /tmp/ami_cleanup.sh",
      "echo '=== AMI Build Complete ==='"
    ]
  }

  # -------------------------------------------------------------------------
  # Post-Processors
  # -------------------------------------------------------------------------

  post-processor "manifest" {
    output     = "cesm-ami-manifest.json"
    strip_path = true
  }
}
