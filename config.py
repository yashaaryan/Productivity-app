TENANT_ID = "<YOUR_TENANT_ID>"
CLIENT_ID = "<YOUR_CLIENT"
CLIENT_SECRET = ""

# Organizer whose meetings you want to analyze
ORGANIZER_USER_ID = "<organizer-upn-or-object-id>"

# Date range (UTC ISO 8601)
DATE_FROM = "2025-10-01T00:00:00Z"
DATE_TO = "2025-10-31T23:59:59Z"

AUTHORITY = f"https://login.microsoftonline.com/{TENANT_ID}"
SCOPE = ["https://graph.microsoft.com/.default"]
GRAPH_BASE = "https://graph.microsoft.com/v1.0"