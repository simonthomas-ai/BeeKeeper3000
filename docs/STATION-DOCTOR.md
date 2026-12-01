# BeeKeeper station preflight

The preflight is a read-only diagnostic for the two-repository station reference implementation. It checks repository files, Python/Node versions, bridge cursor safety, local service APIs, and an optional model manifest. It does not install software, create secrets, alter databases, send detections, download data, or change services.

Run from the BeeKeeper3000 repository root:

## Windows PowerShell

~~~powershell
python .\scripts\station_doctor.py --monitor-repo ..\Beekeeper-Monitor --no-model
~~~

## Linux

~~~sh
python3 scripts/station_doctor.py --monitor-repo ../Beekeeper-Monitor --no-model
~~~

For a No-AI field preflight, keep `--no-model` enabled. It takes precedence over both `--model-manifest` and `BEEKEEPER_MODEL_MANIFEST`; the doctor does not read a model file, import ONNX Runtime or execute synthetic inference. Remove this flag only for a separately planned model smoke test.

The source API and Monitor checks use read-only GET requests to literal loopback IP addresses only (`127.0.0.0/8` or `::1`); DNS hostnames such as `localhost` are rejected to avoid DNS rebinding. HTTP redirects are not followed. To verify authenticated reads, run the doctor in a shell that has the correct secret environment variables loaded. The values are never printed:

- \`HORNET3000_API_KEY\`
- \`BEEKEEPER_MONITOR_INGEST_TOKEN\` or \`VESPAGUARD_INGEST_TOKEN\`

Set \`BRIDGE_REQUIRE_CURSOR=true\` and a persistent \`BRIDGE_STATE_FILE\` for the bridge configuration check. The doctor deliberately fails when the lossy latest-only compatibility mode is enabled.


## Read-only storage-path inspection

The doctor inspects the configured paths below using filesystem metadata only:

- HORNET3000_EVENT_DB
- VESPAGUARD_INGEST_DB
- BEEKEEPER_CAMERA_OUTBOX
- BRIDGE_STATE_FILE

It requires a target inside a dedicated data directory and rejects parent-traversal segments, symbolic links/reparse points, non-regular targets, multiple hard links, unsafe POSIX permissions for other users, and unsafe existing SQLite sidecars (-wal, -shm, -journal), including orphan sidecars when the main database file is absent. It does not open a database, read file contents, create directories, change permissions, or print the configured path. An unset variable or absent target is reported as WARN, not silently treated as a successful inspection. The values come from the doctor process environment: run it as the same service account with the same storage-path variables as the station services. A variable missing from the shell produces WARN and is not evidence that the service's actual path is safe.

On Windows the doctor can inspect reparse-point and link-count metadata, but it does not claim to validate NTFS ACLs. Review the actual state and backup directories with Get-Acl and run the protected backup/restore preflight. POSIX group access is reported as a warning because the doctor cannot determine whether every member of that group is an approved service operator.

These checks are a read-only preflight, not a race-free guarantee against a concurrent process changing the directory after inspection. Keep station data directories private and stop the station before any manual backup/restore operation.

## Optional checks

Model manifest, ONNX CPU runtime and a synthetic inference smoke test:

~~~powershell
python .\scripts\station_doctor.py --model-manifest "$env:LOCALAPPDATA\BeeKeeper3000\models\manifest.json"
~~~

If the manifest and optional camera dependencies pass, the doctor runs one inference on a synthetic all-zero frame at the manifest's input dimensions. It discards the detections locally and does not open a camera, queue an event, or contact a service. This checks that the installed ONNX graph can execute through the configured CPU detector contract; it does not validate biological accuracy, calibration, throughput, or field performance. No model is included, and the example manifest remains deliberately invalid.

Inspect a locally supplied ONNX graph without creating a manifest or running inference:

~~~powershell
python -m camera.model_inspector "$env:LOCALAPPDATA\BeeKeeper3000\models\candidate.onnx"
~~~

The report contains the file size, SHA-256, runtime provider, and actual graph input/output names, types, and shapes. It is local stdout only and does not establish licensing, class labels, or field fitness. Treat the graph as untrusted input and inspect only after reviewing its provenance.

One-frame camera check (explicit opt-in; set the source in the environment so RTSP credentials do not appear in shell history or process arguments):

~~~powershell
$env:BEEKEEPER_CAMERA_SOURCE = "0"
python .\scripts\station_doctor.py --no-model --test-camera
~~~

Connect-only MeshCore hardware check (explicit opt-in; no packet transmitted):

~~~powershell
python .\scripts\station_doctor.py --probe-radio --radio-port "COM5" --station-id "station-test" --signing-key "C:\Secure\meshcore-test-ed25519.pem"
~~~

The radio check uses a dedicated test identity. It only opens and closes the serial connection. It never sends the hardware-probe heartbeat. Use a private key created solely for testing and follow the radio manufacturer's and national frequency/power requirements.

## Result interpretation

- \`PASS\`: the check was verified in this execution.
- \`WARN\`: optional hardware/model configuration is absent or authentication could not be verified because the secret was not available to this shell.
- \`FAIL\`: a required file, version, local service contract, path or enabled safety setting is invalid.

Exit code 1 means at least one FAIL. WARN-only runs exit 0 but are not a field-acceptance certificate. A successful synthetic inference smoke test proves only that the configured graph executed on a synthetic frame; it does not prove radio range, camera compatibility, classification quality, triangulation accuracy, GDPR compliance, or successful field operation. Test the real station and documented acceptance plan before deployment.
