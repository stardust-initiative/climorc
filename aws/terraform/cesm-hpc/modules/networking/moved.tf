# =============================================================================
# Moved blocks (adding count to existing resources)
# =============================================================================
# Resources moved from non-indexed to indexed [0] after adding create_vpc flag.
# Remove after first successful apply.
# =============================================================================

moved {
  from = aws_vpc.main
  to   = aws_vpc.main[0]
}
moved {
  from = aws_internet_gateway.main
  to   = aws_internet_gateway.main[0]
}
moved {
  from = aws_route_table.public
  to   = aws_route_table.public[0]
}
moved {
  from = aws_vpc_endpoint.s3
  to   = aws_vpc_endpoint.s3[0]
}
moved {
  from = aws_vpc_endpoint.dynamodb
  to   = aws_vpc_endpoint.dynamodb[0]
}
