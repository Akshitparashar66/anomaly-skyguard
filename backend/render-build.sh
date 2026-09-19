#!/usr/bin/env bash
# exit on error
set -o errexit

# Install dependencies
pip install -r requirements.txt

# Unzip the ML artifacts
echo "Unzipping ML artifacts..."
unzip -o ../ml/skyguard_artifacts.zip -d ml_artifacts/

# The bundle above carries cross-sensor models fitted with wind and rainfall
# among their predictors. This build scores temperature, humidity and pressure
# only and no longer carries wind at all, so those models cannot be used -- the
# engine refuses to score without the three-parameter overlay. It is 13 MB of
# trees that rebuild from the committed archive in well under a minute, which is
# cheaper than carrying them in git.
echo "Fitting the three-parameter cross-sensor overlay..."
python ../ml/train_core3.py

# Measure the severity bands now rather than on the first request. Building the
# station calibration means a full pass over the archive, which is minutes of
# work -- inside the boot path that is spent against the start-up timeout, on
# every cold start, and a free instance cold-starts whenever it has been idle.
# Constructing the engine runs exactly the runtime path (base bundle, core-3
# overlay, then calibration) and writes the cache next to the artifacts, where
# the web service picks it up.
echo "Warming the station calibration cache..."
python -c "from app.engine import DetectionEngine; DetectionEngine()"
