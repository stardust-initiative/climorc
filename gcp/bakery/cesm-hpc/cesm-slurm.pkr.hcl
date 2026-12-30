# =============================================================================
# CESM Image Builder for GCP Cluster Toolkit
# =============================================================================
# This Packer template builds a custom GCP image based on the SchedMD
# Slurm HPC Rocky Linux 9 image (slurm-gcp 6.12) with CESM dependencies
# installed. The Rocky 9 / glibc 2.34 toolchain brings GCP closer to the
# AWS ParallelCluster environment (issue #91).
#
# Build command:
#   packer init cesm-slurm.pkr.hcl
#   packer build -var 'project_id=YOUR_PROJECT' cesm-slurm.pkr.hcl
# =============================================================================

packer {
  required_plugins {
    googlecompute = {
      version = ">= 1.1.0"
      source  = "github.com/hashicorp/googlecompute"
    }
  }
}

# -----------------------------------------------------------------------------
# Variables
# -----------------------------------------------------------------------------

variable "project_id" {
  type        = string
  description = "GCP project ID"
}

variable "zone" {
  type        = string
  description = "GCP zone to build the image in (required; `climorc gcp image build` passes it)"
}

variable "machine_type" {
  type        = string
  default     = "c3-standard-44"
  description = "Machine type for building the image (needs sufficient CPU for compilation)"
}

variable "image_family" {
  type        = string
  default     = "cesm-slurm-rocky9"
  description = "Image family name. Rocky 9 / slurm-gcp 6.12 images live in their own family (cesm-slurm-rocky9) so they never feed a deployment still on the Rocky 8 / slurm-gcp 6.11 'cesm-slurm' family (issue #91)."
}

variable "image_name_prefix" {
  type        = string
  default     = "cesm-slurm-rocky9"
  description = "Prefix for the image name"
}

variable "network" {
  type        = string
  default     = "default"
  description = "VPC network to use for building"
}

variable "subnetwork" {
  type        = string
  default     = ""
  description = "Subnetwork to use (optional)"
}

variable "slurm_image_project" {
  type        = string
  default     = "schedmd-slurm-public"
  description = "Project containing the base Slurm image"
}

variable "enable_observability" {
  description = "Install observability tools (Alloy, slurm-exporter, GPTL parser)"
  type        = bool
  default     = true
}

variable "slurm_image_family" {
  type        = string
  default     = "slurm-gcp-6-12-hpc-rocky-linux-9"
  description = "Base Slurm image family from schedmd-slurm-public project"
}

# Changes together with slurm_image_family: it is the kernel series the base
# image's lustre-client DKMS module builds for. pin_boot_kernel.sh makes the
# highest installed kernel of this series the default boot entry and fails the
# build unless lustre.ko exists for it. When moving to a new base image, validate
# lustre-client on its kernel and update both.
#
# (#239) The rolling base family moved to Rocky 9.8. Its head,
# slurm-gcp-6-12-hpc-rocky-linux-9-20260812, ships only el9_8 kernels
# (5.14.0-687.31.1+2.1.el9_8_ciq, 5.14.0-687.24.1+2.1.el9_8_ciq) and no el9_7,
# so the previous el9_7 default aborted every build. The older el9_7 base images
# are no longer published, so pinning back is not an option. lustre.ko is proven
# to build for this series by pin_boot_kernel.sh's own check, which is what
# gates the image.
variable "boot_kernel_series" {
  type        = string
  default     = "el9_8"
  description = "Kernel release series to pin as the default boot kernel (matches the base image's lustre-client DKMS support)"

  validation {
    condition     = can(regex("^el[0-9]+_[0-9]+$", var.boot_kernel_series))
    error_message = "The boot_kernel_series value must look like el<major>_<minor>, e.g. el9_7."
  }
}

# -----------------------------------------------------------------------------
# Local Variables
# -----------------------------------------------------------------------------

locals {
  timestamp  = formatdate("YYYYMMDD-hhmmss", timestamp())
  image_name = "${var.image_name_prefix}-${local.timestamp}"
}

# -----------------------------------------------------------------------------
# Source: SchedMD Slurm HPC Rocky Linux 9 Image (slurm-gcp 6.12)
# -----------------------------------------------------------------------------

source "googlecompute" "cesm" {
  project_id              = var.project_id
  zone                    = var.zone
  machine_type            = var.machine_type
  service_account_email   = var.builder_service_account_email
  source_image_family     = var.slurm_image_family
  source_image_project_id = [var.slurm_image_project]

  image_name        = local.image_name
  image_family      = var.image_family
  image_description = "CESM-ready image based on SchedMD Slurm HPC Rocky Linux 9 (slurm-gcp 6.12)"

  # Network configuration
  network    = var.network
  subnetwork = var.subnetwork != "" ? var.subnetwork : null

  # Use IAP tunnel for SSH (VPC only allows SSH from IAP ranges)
  use_iap = true

  # Use external IP for downloading packages during build
  use_internal_ip  = false
  omit_external_ip = false

  # Network tags (cesm-cluster tag allows IAP SSH via firewall rule)
  tags = ["cesm-cluster"]

  # SSH configuration (Rocky Linux uses rocky user by default)
  ssh_username = "packer"

  # Disk configuration
  disk_size = 200
  disk_type = "pd-ssd"

  # Labels
  image_labels = {
    environment = "hpc"
    purpose     = "cesm"
    project     = "cesm-hpc"
    component   = "image"
    build_date  = local.timestamp
    managed_by  = "packer"
  }

  # Instance labels during build
  labels = {
    packer_build = "cesm-slurm"
    project      = "cesm-hpc"
    component    = "image"
  }

  # Metadata
  metadata = {
    enable-oslogin = "FALSE"
  }
}

# -----------------------------------------------------------------------------
# Build Configuration
# -----------------------------------------------------------------------------

build {
  name    = "cesm-slurm"
  sources = ["source.googlecompute.cesm"]

  # -------------------------------------------------------------------------
  # Phase 1: GCP Base Setup
  # -------------------------------------------------------------------------

  provisioner "file" {
    source      = "${path.root}/provision/gcp_base.sh"
    destination = "/tmp/gcp_base.sh"
  }

  provisioner "shell" {
    inline = [
      "echo '=== Phase 1: GCP Base Setup ==='",
      "chmod +x /tmp/gcp_base.sh",
      "sudo /tmp/gcp_base.sh",
      "rm -f /tmp/gcp_base.sh"
    ]
  }

  # Pin the boot kernel to var.boot_kernel_series and verify lustre.ko for it;
  # fails the build with guidance when the base image has no such kernel (#239).
  provisioner "file" {
    source      = "${path.root}/provision/pin_boot_kernel.sh"
    destination = "/tmp/pin_boot_kernel.sh"
  }

  provisioner "shell" {
    inline = [
      "echo '=== Phase 1b: Pin Boot Kernel ==='",
      "chmod +x /tmp/pin_boot_kernel.sh",
      "sudo env BOOT_KERNEL_SERIES=${var.boot_kernel_series} /tmp/pin_boot_kernel.sh",
      "rm -f /tmp/pin_boot_kernel.sh"
    ]
  }

  # -------------------------------------------------------------------------
  # Phase 2: Network Tuning for HPC
  # -------------------------------------------------------------------------

  provisioner "file" {
    source      = "${path.root}/provision/gcp_network_tuning.sh"
    destination = "/tmp/gcp_network_tuning.sh"
  }

  provisioner "shell" {
    inline = [
      "echo '=== Phase 2: Network Tuning ==='",
      "chmod +x /tmp/gcp_network_tuning.sh",
      "sudo /tmp/gcp_network_tuning.sh",
      "rm -f /tmp/gcp_network_tuning.sh"
    ]
  }

  # -------------------------------------------------------------------------
  # Phase 3: Install gcsfuse
  # -------------------------------------------------------------------------

  provisioner "file" {
    source      = "${path.root}/provision/install_gcsfuse.sh"
    destination = "/tmp/install_gcsfuse.sh"
  }

  provisioner "shell" {
    inline = [
      "echo '=== Phase 3: Installing gcsfuse ==='",
      "chmod +x /tmp/install_gcsfuse.sh",
      "sudo /tmp/install_gcsfuse.sh",
      "rm -f /tmp/install_gcsfuse.sh"
    ]
  }

  # -------------------------------------------------------------------------
  # Phase 3b: Install python3.11 for Ansible target compatibility
  # -------------------------------------------------------------------------
  # Rocky 9 ships python3.9 as the default python3; ansible-core 2.18 needs
  # python 3.10+ on target hosts. Inventory points ansible_python_interpreter
  # at /usr/bin/python3.11.

  provisioner "shell" {
    inline = [
      "echo '=== Phase 3b: Installing python3.11 (Ansible target) ==='",
      "sudo dnf install -y python3.11"
    ]
  }

  # -------------------------------------------------------------------------
  # Phase 4: Install CESM Scientific Libraries
  # -------------------------------------------------------------------------

  provisioner "file" {
    source      = "${path.root}/../../../shared/bakery/install_cesm_deps.sh"
    destination = "/tmp/install_cesm_deps.sh"
  }

  provisioner "shell" {
    inline = [
      "echo '=== Phase 4: Installing CESM Scientific Libraries ==='",
      "chmod +x /tmp/install_cesm_deps.sh",
      # Source Intel MPI so install_cesm_deps.sh builds against base gcc/gfortran 11.5
      "sudo bash -c 'source /opt/intel/mpi/latest/env/vars.sh && /tmp/install_cesm_deps.sh'",
      "rm -f /tmp/install_cesm_deps.sh"
    ]
    # Allow longer timeout for library compilation
    timeout = "60m"
  }

  # -------------------------------------------------------------------------
  # Phase 5: Configure Environment
  # -------------------------------------------------------------------------

  provisioner "shell" {
    inline = [
      "echo '=== Phase 5: Configuring Environment ==='",

      # Create CESM-specific environment module
      "sudo mkdir -p /usr/share/modules/modulefiles/cesm",

      # Create modulefile for CESM 2.1.5 environment
      "sudo tee /usr/share/modules/modulefiles/cesm/2.1.5 > /dev/null << 'MODULEFILE'",
      "#%Module1.0",
      "##",
      "## CESM 2.1.5 Environment Module for GCP Cluster Toolkit",
      "##",
      "",
      "proc ModulesHelp { } {",
      "    puts stderr \"Sets up environment for CESM 2.1.5 on GCP Cluster Toolkit\"",
      "}",
      "",
      "module-whatis \"CESM 2.1.5 environment for GCP HPC with Intel MPI\"",
      "",
      "# CESM paths",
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
      "# Intel MPI paths",
      "prepend-path PATH /opt/intel/mpi/latest/bin",
      "prepend-path LD_LIBRARY_PATH /opt/intel/mpi/latest/lib",
      "prepend-path LD_LIBRARY_PATH /opt/intel/mpi/latest/lib/release",
      "",
      "# Add CESM paths",
      "prepend-path PATH /shared/cesm/CESM2.1.5/CESM2.1.5/cime/scripts",
      "prepend-path PATH /opt/cesm/netcdf/bin",
      "prepend-path LD_LIBRARY_PATH /opt/cesm/netcdf/lib",
      "prepend-path LD_LIBRARY_PATH /opt/cesm/pnetcdf/lib",
      "prepend-path LD_LIBRARY_PATH /opt/cesm/hdf5/lib",
      "",
      "# Intel MPI: use system libfabric (GCP-tailored)",
      "setenv I_MPI_OFI_LIBRARY_INTERNAL 0",
      "",
      "# Stack size",
      "setenv OMP_STACKSIZE 256M",
      "MODULEFILE",

      # Create a default symlink
      "sudo ln -sf /usr/share/modules/modulefiles/cesm/2.1.5 /usr/share/modules/modulefiles/cesm/default",

      # Create profile.d script for auto-loading CESM + Intel MPI environment
      "sudo tee /etc/profile.d/z-cesm.sh > /dev/null << 'PROFILE'",
      "# CESM + base GCC 11.5 + Intel MPI environment setup (auto-loaded on login)",
      "source /opt/intel/mpi/latest/env/vars.sh 2>/dev/null || true",
      "export LD_LIBRARY_PATH=\"/opt/intel/mpi/latest/lib:/opt/intel/mpi/latest/lib/release:/opt/cesm/netcdf/lib:/opt/cesm/hdf5/lib:/opt/cesm/pnetcdf/lib:$${LD_LIBRARY_PATH}\"",
      "export PATH=\"/opt/intel/mpi/latest/bin:/opt/cesm/netcdf/bin:/shared/cesm/CESM2.1.5/CESM2.1.5/cime/scripts:$${PATH}\"",
      "export CESM_ROOT=/shared/cesm/CESM2.1.5",
      "export CESM_INPUT_ROOT=/shared/cesm/inputdata",
      "export I_MPI_OFI_LIBRARY_INTERNAL=0",
      "PROFILE",
      "sudo chmod 644 /etc/profile.d/z-cesm.sh"
    ]
  }

  # -------------------------------------------------------------------------
  # Phase 5b: Install Observability Tools
  # -------------------------------------------------------------------------
  # Alloy (metric/log shipper), prometheus-slurm-exporter, Darshan, GPTL parser

  provisioner "file" {
    source      = "provision/install_observability.sh"
    destination = "/tmp/install_observability.sh"
  }

  provisioner "shell" {
    inline = [
      var.enable_observability ? "echo '=== Phase 5b: Installing Darshan ===' && sudo bash /tmp/install_observability.sh" : "echo '=== Phase 5b: Skipping Darshan (observability disabled) ==='",
      "rm -f /tmp/install_observability.sh"
    ]
  }

  # -------------------------------------------------------------------------
  # Phase 6: Install Bootstrap Scripts (init_cesm.sh + setup_cesm.sh)
  # -------------------------------------------------------------------------
  # init_cesm.sh (the stub boot) and setup_cesm.sh (the CESM installer it
  # invokes) are baked into the image so a stub boot needs no script-mirror
  # download. All other scripts (sync, mods, configs, profile.d) are installed
  # by the Ansible config layer after the cluster is up.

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
      "echo '=== Phase 6: Installing Bootstrap Scripts ==='",
      "sudo mkdir -p /opt/cesm/setup",
      "sudo install -m 755 /tmp/init_cesm.sh /opt/cesm/setup/init_cesm.sh",
      "sudo install -m 755 /tmp/setup_cesm.sh /opt/cesm/setup/setup_cesm.sh",
      "rm -f /tmp/init_cesm.sh /tmp/setup_cesm.sh",
      "echo 'Bootstrap scripts installed to /opt/cesm/setup/'"
    ]
  }

  # -------------------------------------------------------------------------
  # Phase 7: Validation
  # -------------------------------------------------------------------------

  provisioner "shell" {
    inline = [
      "echo '=== Phase 7: Validation ==='",

      # Verify libraries
      "echo 'Checking NetCDF installation...'",
      "ls -la /opt/cesm/netcdf/lib/libnetcdf* || echo 'WARNING: NetCDF not found'",

      "echo 'Checking HDF5 installation...'",
      "ls -la /opt/cesm/hdf5/lib/libhdf5* || echo 'WARNING: HDF5 not found'",

      "echo 'Checking PnetCDF installation...'",
      "ls -la /opt/cesm/pnetcdf/lib/libpnetcdf* || echo 'WARNING: PnetCDF not found'",

      # Test nf-config
      "echo 'Testing nf-config...'",
      "/opt/cesm/netcdf/bin/nf-config --all || echo 'WARNING: nf-config failed'",

      # Verify base GCC/gfortran (expect 11.5)
      "echo 'Checking base GCC...'",
      "gcc --version | head -1",
      "gfortran --version | head -1",

      # Verify Intel MPI
      "echo 'Checking Intel MPI installation...'",
      "test -x /opt/intel/mpi/latest/bin/mpicc && echo 'Intel MPI mpicc: OK' || echo 'ERROR: Intel MPI mpicc not found'",
      "test -x /opt/intel/mpi/latest/bin/mpirun && echo 'Intel MPI mpirun: OK' || echo 'ERROR: Intel MPI mpirun not found'",
      "/opt/intel/mpi/latest/bin/mpicc --version 2>&1 | head -1 || true",

      # Verify bootstrap scripts
      "echo 'Checking bootstrap scripts...'",
      "test -x /opt/cesm/setup/init_cesm.sh && echo 'init_cesm.sh: OK'",
      "test -x /opt/cesm/setup/setup_cesm.sh && echo 'setup_cesm.sh: OK'",

      # Check Google Cloud Ops Agent
      "echo 'Checking Google Cloud Ops Agent...'",
      "systemctl is-active google-cloud-ops-agent || echo 'WARNING: Ops Agent not running'",

      "echo '=== Validation Complete ==='"
    ]
  }

  # -------------------------------------------------------------------------
  # Phase 8: Cleanup
  # -------------------------------------------------------------------------

  provisioner "shell" {
    inline = [
      "echo '=== Phase 8: Cleanup ==='",

      # sackd stays off in the image. It is only for login nodes, and slurm-gcp's
      # setup.py enables it there itself, after writing its --conf-server. Enabled
      # here, it also started on the controller and every compute node, where it has
      # no --conf-server: it looked for a DNS SRV record that does not exist, timed
      # out and restarted every ~90 s for the life of the node, and filled about
      # two-thirds of compute-node syslog shipped to Cloud Logging.
      "sudo systemctl enable munge 2>/dev/null || true",
      "sudo systemctl disable sackd 2>/dev/null || true",
      "sudo systemctl enable slurmcmd.timer 2>/dev/null || true",

      # Install login node Slurm fixup service
      # The login node's setup.py can abort if controller NFS mounts
      # are not ready yet (race condition). This service retries the
      # munge key copy and sackd startup until the controller is ready.
      "sudo tee /opt/cesm/setup/login_slurm_fixup.sh > /dev/null << 'FIXUPSCRIPT'",
      "#!/bin/bash",
      "set -euo pipefail",
      "LOG=/var/log/login_slurm_fixup.log",
      "log_msg() { echo \"[$(date)] $1\" | tee -a \"$LOG\"; }",
      "",
      "# Only run on login nodes (not controller)",
      "HOSTNAME=$(hostname)",
      "if [[ ! \"$HOSTNAME\" =~ login ]]; then",
      "    log_msg \"Not a login node ($HOSTNAME), skipping fixup\"",
      "    exit 0",
      "fi",
      "",
      "CONTROLLER_MUNGE_KEY=/opt/apps/adm/slurm/munge/munge.key",
      "LOCAL_MUNGE_KEY=/etc/munge/munge.key",
      "MAX_RETRIES=30",
      "RETRY_INTERVAL=10",
      "",
      "log_msg \"Login node Slurm fixup starting\"",
      "",
      "# Wait for controller NFS exports to be available",
      "for i in $(seq 1 $MAX_RETRIES); do",
      "    if [ -f \"$CONTROLLER_MUNGE_KEY\" ]; then",
      "        log_msg \"Munge key available (attempt $i)\"",
      "        break",
      "    fi",
      "    log_msg \"Waiting for controller munge key (attempt $i/$MAX_RETRIES)...\"",
      "    sleep $RETRY_INTERVAL",
      "done",
      "",
      "if [ ! -f \"$CONTROLLER_MUNGE_KEY\" ]; then",
      "    log_msg \"ERROR: Munge key not found after $MAX_RETRIES retries\"",
      "    exit 1",
      "fi",
      "",
      "# Copy munge key and restart munge",
      "if ! cmp -s \"$CONTROLLER_MUNGE_KEY\" \"$LOCAL_MUNGE_KEY\" 2>/dev/null; then",
      "    cp \"$CONTROLLER_MUNGE_KEY\" \"$LOCAL_MUNGE_KEY\"",
      "    chown munge:munge \"$LOCAL_MUNGE_KEY\"",
      "    chmod 400 \"$LOCAL_MUNGE_KEY\"",
      "    systemctl restart munge",
      "    log_msg \"Munge key updated and service restarted\"",
      "else",
      "    log_msg \"Munge key already current\"",
      "fi",
      "",
      "# Ensure sackd is running (configless Slurm mode)",
      "systemctl enable --now sackd 2>/dev/null || true",
      "systemctl enable --now slurmcmd.timer 2>/dev/null || true",
      "",
      "# Verify",
      "if systemctl is-active --quiet sackd; then",
      "    log_msg \"sackd is running - login node ready\"",
      "else",
      "    log_msg \"WARNING: sackd failed to start\"",
      "fi",
      "FIXUPSCRIPT",
      "sudo chmod +x /opt/cesm/setup/login_slurm_fixup.sh",

      # Create systemd service for the fixup
      "sudo tee /etc/systemd/system/login-slurm-fixup.service > /dev/null << 'SERVICEUNIT'",
      "[Unit]",
      "Description=Login node Slurm fixup (munge key and sackd)",
      "After=network-online.target",
      "Wants=network-online.target",
      "",
      "[Service]",
      "Type=oneshot",
      "ExecStart=/opt/cesm/setup/login_slurm_fixup.sh",
      "RemainAfterExit=true",
      "",
      "[Install]",
      "WantedBy=multi-user.target",
      "SERVICEUNIT",
      "sudo systemctl enable login-slurm-fixup.service 2>/dev/null || true",

      # Clean package cache
      "sudo dnf clean all",

      # Remove temporary files
      "sudo rm -rf /tmp/*",

      # Clear logs
      "sudo truncate -s 0 /var/log/*.log 2>/dev/null || true",

      # Note: Do NOT remove SSH host keys on Rocky 9. The sshd-keygen@
      # oneshot services may not re-run reliably after image creation,
      # leaving sshd unable to complete key exchange on first boot.

      # Ship no static hostname (#4). Otherwise /etc/hostname keeps the build VM's
      # name (packer-<uuid>) and every node boots under it until google-guest-agent
      # renames the host. slurm-gcp's setup.py looks the node up by hostname, so a
      # node that loses that race aborts setup ("does not start with cluster name"),
      # never starts slurmd, and is NODE_FAILed after ResumeTimeout (30 min).
      # With the file empty, systemd uses the DHCP/metadata name from first network-up.
      # (/etc/machine-id is left alone: emptying it makes systemd treat the next boot
      # as a first boot and re-apply unit presets, which could undo the enables above.)
      "sudo truncate -s 0 /etc/hostname",
      "test ! -s /etc/hostname || { echo 'ERROR: /etc/hostname is not empty'; exit 1; }",

      # Clear bash history
      "cat /dev/null > ~/.bash_history",
      "history -c",

      "echo '=== Image Build Complete ==='"
    ]
  }

  # -------------------------------------------------------------------------
  # Post-Processors
  # -------------------------------------------------------------------------

  post-processor "manifest" {
    output     = "cesm-slurm-manifest.json"
    strip_path = true
  }
}

variable "builder_service_account_email" {
  type        = string
  default     = null
  description = "Explicit builder identity; null preserves the existing default Compute identity behavior."
}
