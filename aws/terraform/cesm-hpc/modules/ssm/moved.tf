# =============================================================================
# Moved blocks (state migration: adding count to SSM document)
# =============================================================================
# Remove after all deployments have been applied successfully.
# =============================================================================

moved {
  from = aws_ssm_document.session_manager_prefs
  to   = aws_ssm_document.session_manager_prefs[0]
}
