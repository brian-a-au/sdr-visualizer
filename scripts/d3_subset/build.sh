#!/bin/sh
# Rebuild src/sdr_visualizer/render/static/d3.min.js from the locked D3 modules.
# Only a maintainer who changes the D3 parts needs this, with Node.js and npm.
# The module versions are those of D3 7.9.0.
set -eu
cd "$(dirname "$0")"
npm ci --ignore-scripts --no-audit --no-fund
node node_modules/esbuild/bin/esbuild entry.mjs --bundle --minify --format=iife \
  --global-name=d3 --legal-comments=none \
  --banner:js="// Subset of https://d3js.org v7.9.0 Copyright 2010-2023 Mike Bostock. See THIRD_PARTY_LICENSES." \
  --outfile=../../src/sdr_visualizer/render/static/d3.min.js
