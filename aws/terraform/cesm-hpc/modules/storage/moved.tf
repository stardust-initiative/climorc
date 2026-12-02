# =============================================================================
# Moved blocks (state migration: adding count to shared resources)
# =============================================================================
# These blocks handle the state key change from resource.name to
# resource.name[0] when create_storage was added. Remove after all
# deployments have been applied successfully.
# =============================================================================

moved {
  from = aws_s3_bucket.cesm_data
  to   = aws_s3_bucket.cesm_data[0]
}
moved {
  from = aws_s3_bucket_versioning.cesm_data
  to   = aws_s3_bucket_versioning.cesm_data[0]
}
moved {
  from = aws_s3_bucket_server_side_encryption_configuration.cesm_data
  to   = aws_s3_bucket_server_side_encryption_configuration.cesm_data[0]
}
moved {
  from = aws_s3_bucket_policy.cesm_data_fsx
  to   = aws_s3_bucket_policy.cesm_data_fsx[0]
}
moved {
  from = aws_s3_object.fsx_backup_folder
  to   = aws_s3_object.fsx_backup_folder[0]
}
moved {
  from = aws_s3_object.cesm_init_script
  to   = aws_s3_object.cesm_init_script[0]
}
