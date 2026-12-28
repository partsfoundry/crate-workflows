- `helpers/organization_variables.py` takes GitHub Actions organization variables and falls back only
  for the organizations the legacy settings name. It refuses a missing, empty or malformed variable
  with the variable, organization and documentation page named, and reads repository overrides
  over organization values through the API; no workflow or script uses the reader yet.
