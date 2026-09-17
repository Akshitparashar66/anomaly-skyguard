#!/usr/bin/env bash
# exit on error
set -o errexit

# Install dependencies
pip install -r requirements.txt

# Unzip the ML artifacts
echo "Unzipping ML artifacts..."
unzip -o ../ml/skyguard_artifacts.zip -d ml_artifacts/
