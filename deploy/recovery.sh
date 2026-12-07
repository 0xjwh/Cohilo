#!/bin/bash
# Matched PostgreSQL, attachment, valuation and TLS recovery for the private HTTPS installation.
# Abort on command failures, unset variables and pipeline failures; failed backups keep writers stopped.
set -euo pipefail
# Create private backup files by default.
umask 077
# Require three arguments and a safe Compose project identifier before selecting any resources.
if [[ $# != 3 || ! $3 =~ ^[a-z0-9][a-z0-9_-]*$ ]]; then
    # Print the required operation, destination directory and target Compose project to standard error.
    echo 'Usage: bash deploy/recovery.sh save|restore BACKUP_DIRECTORY COMPOSE_PROJECT' >&2
    # Return a command-usage error code.
    exit 2
fi
# Select the save or restore branch using the first argument.
mode=$1
# Resolve the supplied backup path even before it exists; GNU realpath -m is available in the Linux VM.
dest=$(realpath -m -- "$2")
# Keep all Compose operations scoped to the requested project.
project=$3
# Refuse to run outside a release containing the HTTPS overlay.
[[ -f deploy/compose.https.yaml ]] || { echo 'Run from the transferred release.' >&2; exit 1; }
# Define a shorthand that always uses the selected credentials, project and both Compose files; forward every argument.
dc() { docker compose --env-file "$credentials" -p "$project" -f compose.yaml -f deploy/compose.https.yaml "$@"; }
# Dispatch to one of the supported operations.
case "$mode" in
# Save one coordinated database/file/TLS recovery point.
save)
    # For saving, read credentials from the currently installed release.
    credentials=deploy.env
    # Create a new owner-only destination; fail if it already exists instead of mixing two backup generations.
    mkdir -m 700 -- "$dest"
    # Remember whether the worker was running so its previous state can be restored afterward.
    active_worker=0
    # Inspect the systemd worker without printing status output.
    if systemctl is-active --quiet research-worker; then
        # Record that this backup stopped a previously active worker.
        active_worker=1
        # Stop the worker before stopping API writers and copying persistent state.
        sudo systemctl stop research-worker
    fi
    # Stop external proxy traffic and application writers; leave PostgreSQL running for pg_dump.
    dc stop proxy app
    # Preserve the matching configuration with owner-only permissions.
    install -m0600 "$credentials" "$dest/deploy.env"
    # Write a custom-format database dump; omit ownership/ACL commands for restoration under the target role.
    dc exec -T db pg_dump -U workspace -d workspace -Fc --no-owner --no-acl > "$dest/workspace.dump"
    # Use a temporary app container solely to archive the Hub volume to standard output.
    # --rm removes it, -T disables a terminal, and --no-deps prevents starting other services.
    dc run --rm -T --no-deps app tar -C /var/lib/research/files -cf - . > "$dest/hub-files.tar"
    # Archive valuation artifacts as a second coordinated file tree.
    dc run --rm -T --no-deps app tar -C /var/lib/research/valuation/StockValution -cf - . > "$dest/valuations.tar"
    # Run tar instead of Caddy to save its /data volume, including the private certificate authority.
    dc run --rm -T --no-deps --entrypoint tar proxy -C /data -cf - . > "$dest/proxy-data.tar"
    # List required backup members whose contents will be checksummed.
    objects=(workspace.dump hub-files.tar valuations.tar proxy-data.tar deploy.env)
    # If worker spool state exists, preserve it as an additional recovery artifact.
    if sudo test -d /var/lib/research-worker/spool; then
        # Read the private spool with sudo and stream it into the owner-only backup file.
        sudo tar -C /var/lib/research-worker -cf - spool > "$dest/worker-spool.tar"
        # Include the optional spool archive in the integrity manifest.
        objects+=(worker-spool.tar)
    fi
    # Compute SHA-256 for all saved objects from inside the destination so recorded paths remain relative.
    (cd "$dest" && sha256sum "${objects[@]}" > SHA256SUMS)
    # Normally resume services after a successful backup; maintenance callers may explicitly keep them stopped.
    if [[ ${WORKSPACE_BACKUP_KEEP_STOPPED:-0} != 1 ]]; then
        # Start the proxy and its dependencies, waiting for successful healthchecks.
        dc up -d --wait proxy
        # Restart the worker only if it was active before this backup.
        if (( active_worker )); then sudo systemctl start research-worker; fi
    fi
    # Remind the operator that matching source and a separate encrypted copy complete the recovery set.
    echo 'Matched backup complete. Copy it and the corresponding source release to encrypted backup storage.'
    # End the save branch so execution cannot fall through to restore.
    ;;
# Restore only into a new Compose project with empty data volumes.
restore)
    # Use credentials saved with this recovery point rather than credentials from a different installation.
    credentials="$dest/deploy.env"
    # Reject a backup without its completed nonempty checksum manifest.
    [[ -s "$dest/SHA256SUMS" ]] || { echo 'Incomplete backup: SHA256SUMS is missing.' >&2; exit 1; }
    # Verify every archived object before creating or changing the recovery installation.
    (cd "$dest" && sha256sum --check SHA256SUMS)
    # Search for any Docker volumes already owned by the requested target project.
    existing=$(docker volume ls -q --filter "label=com.docker.compose.project=$project")
    # Refuse a restore into existing volumes; this avoids silently merging or overwriting another database/file tree.
    [[ -z $existing ]] || { echo 'Recovery requires a new Compose project with empty volumes.' >&2; exit 1; }
    # Require the independent host worker to be stopped while endpoints and restored data are inspected.
    if systemctl is-active --quiet research-worker; then
        # Explain the worker precondition and exit without proceeding.
        echo 'Stop research-worker before switching the test endpoint.' >&2; exit 1
    fi
    # Disable automatic Dashboard source checks in the recovery application.
    export WORKSPACE_SCHEDULER=0
    # Optionally recover using the already-preserved application image from the same release as the backup.
    if [[ -n ${WORKSPACE_RECOVERY_APP_IMAGE:-} ]]; then
        # Verify the specified image exists locally before assigning it to the recovery project.
        docker image inspect "$WORKSPACE_RECOVERY_APP_IMAGE" >/dev/null
        # Keep the credential-bearing rendered configuration in the pipe/memory.
        # Render Compose as JSON and extract only the app image name in an embedded Python validator.
        # The full rendered configuration may include credentials, so it stays in a pipe rather than a saved/logged file.
        target_image=$(dc config --format json | python3 -c '
# Parse JSON from standard input and read the Compose project argument.
import json, sys
# Handle malformed configuration with a concise error instead of a traceback containing input details.
try:
    # Select the application service object from the rendered Compose configuration.
    service = json.load(sys.stdin)["services"]["app"]
    # Reject unexpected non-object data before reading image/build settings.
    if not isinstance(service, dict):
        # Send malformed object types to the common validation failure handler.
        raise TypeError()
# Catch decoding, missing-key and type failures.
except (json.JSONDecodeError, KeyError, TypeError):
    # Terminate the image-selection command with an actionable message.
    sys.exit("Cannot identify the application image in Compose configuration.")
# Use an explicit app image name if Compose supplied one.
image = service.get("image")
# For a build-only service, derive the default Compose image name only when no image key is present.
if "image" not in service and service.get("build"):
    # Compose normally names the built image PROJECT-app.
    image = sys.argv[1] + "-app"
# Require one nonempty image reference with no whitespace before passing it back to the shell.
if not isinstance(image, str) or not image or any(char.isspace() for char in image):
    # Fail instead of passing an invalid or ambiguous reference to Docker.
    sys.exit("Compose application image must be one nonempty image reference.")
# Print only the validated image reference; the shell captures it rather than displaying it.
print(image)
# Close the embedded Python program and supply the target Compose project as its first argument.
' "$project")
        # Defensively reject empty output or multiple output lines from the selector.
        [[ -n $target_image && $target_image != *$'\n'* ]] || { echo 'Cannot identify the recovery app image.' >&2; exit 1; }
        # Ask Compose separately which app image references it will use.
        generated_images=$(dc config --images app)
        # Track whether the derived reference agrees with Compose's own image listing.
        image_found=0
        # Read each reference literally, retaining backslashes and whitespace for exact comparison.
        while IFS= read -r reference; do
            # Accept the exact reference or its implicit :latest spelling.
            if [[ $reference == "$target_image" || $reference == "$target_image:latest" ]]; then image_found=1; fi
        # Feed the captured list into the loop without starting a subshell for its state variable.
        done <<< "$generated_images"
        # Abort if the second Compose view does not confirm the selected image name.
        (( image_found )) || { echo 'Cannot verify the recovery app image in Compose output.' >&2; exit 1; }
        # Give the preserved image the tag the recovery project expects; this does not rebuild or change its contents.
        docker image tag "$WORKSPACE_RECOVERY_APP_IMAGE" "$target_image"
    # If no preserved image was specified, build from the release source supplied by the operator.
    else
        # Build just the application image before any database data is restored.
        dc build app
    fi
    # Initialize the fresh target database and wait until it accepts application-role queries.
    dc up -d --wait db
    # Restore the saved database as one transaction and stop on errors; omit original owner/ACL assignments.
    # The following input redirection reads the custom-format dump from this matched backup.
    dc exec -T db pg_restore -U workspace -d workspace --no-owner --no-acl --exit-on-error \
        --single-transaction < "$dest/workspace.dump"
    # Extract Hub files into the new volume; ignore archived ownership so the app account owns restored files.
    dc run --rm -T --no-deps app tar --no-same-owner -C /var/lib/research/files -xf - < "$dest/hub-files.tar"
    # Restore the matching valuation file tree using the same ownership policy.
    dc run --rm -T --no-deps app tar --no-same-owner -C /var/lib/research/valuation/StockValution -xf - < "$dest/valuations.tar"
    # Restore the TLS/CA data using a temporary proxy container whose command is tar.
    dc run --rm -T --no-deps --entrypoint tar proxy -C /data -xf - < "$dest/proxy-data.tar"
    # Start the recovered proxy/app and wait for readiness, with the scheduler still disabled.
    dc up -d --wait proxy
    # Ask for data inspection before any independent worker is enabled; the spool archive is retained for manual review.
    echo 'Recovery API started with source checks suspended. Inspect the restored data before enabling any worker.'
    # End the restore branch.
    ;;
# Reject any operation other than save or restore with a usage error.
*) echo 'Expected save or restore.' >&2; exit 2 ;;
esac
