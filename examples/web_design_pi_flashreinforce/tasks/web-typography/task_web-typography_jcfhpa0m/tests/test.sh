#!/bin/bash
set -u
mkdir -p /logs/verifier
python /tests/verify.py /home/museum/guide /logs/verifier > /logs/verifier/details.log 2>&1 || {
  printf '{"repertoire":0,"delivery":0,"real_faces":0}\n' > /logs/verifier/reward.json
}
