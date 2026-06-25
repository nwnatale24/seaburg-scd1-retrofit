# Checks for an existing python virtual environment installation.
# If it doesn't exist, create it and install the necessary packages
if ! [[ -d "./venv" ]]; then
    python3 -m venv venv
fi

source venv/bin/activate
pip3 install -r requirements.txt
deactivate
