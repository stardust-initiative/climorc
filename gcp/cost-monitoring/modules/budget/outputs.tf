output "budget_id" {
  description = "Resource name of the created billing budget."
  value       = google_billing_budget.this.id
}
