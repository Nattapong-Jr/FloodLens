Set-Location -LiteralPath $PSScriptRoot
# The coordinator key is created once in data/private/ (ignored by git).
# Set FLOODLENS_COORDINATOR_KEY yourself to use a different key.
python app.py --coordinator-key-file data/private/coordinator-key.txt
