# External Sources

Framewise uses an **external-library model** (the same as Immich's external
libraries): the app itself never mounts SMB shares or reaches out to network
storage. Instead, you make the video files visible to the containers by
mounting them as Docker volumes or bind-mounts, then register the resulting
in-container path in **Settings → Sources**.

## Local bind-mount

Edit `docker/docker-compose.yml`. Under **both** the `api` and `worker`
`volumes:` lists, add a read-only bind-mount:

```yaml
    volumes:
      - "${MEDIA_DIR:-./sample-media}:/media:ro"
      - framewise-data:/data
      - "/Volumes/BigDisk/Movies:/media/movies:ro"   # <-- add this
```

Then register `/media/movies` as a source in the UI.

> Mount into **both** `api` and `worker`. The API needs read access to serve
> video files; the worker needs it to probe and sample frames.

## SMB / NAS via a Docker CIFS volume

Docker can mount a network share at container start without involving the host
OS's SMB stack. Declare a named volume in the top-level `volumes:` block of
`docker-compose.yml`:

```yaml
volumes:
  framewise-data: {}
  framewise-pgdata: {}
  nas-media:
    driver: local
    driver_opts:
      type: cifs
      o: "username=${SMB_USER},password=${SMB_PASS},uid=10001,gid=10001,ro,vers=3.0"
      device: "//nas.local/media"
```

Set `SMB_USER` and `SMB_PASS` in `docker/.env` (see `.env.example`). Then
reference the named volume under **both** services:

```yaml
      - "nas-media:/media/nas:ro"
```

Register `/media/nas` in Settings → Sources.

## GPU / ML service

The GPU ML service (`docker-compose.ml.yml`) does **not** need access to your
video files. It only receives extracted frame images (JPEG, over HTTP) from the
worker. No additional mounts are required there.

## Offline safety

If a mounted path disappears (share offline, drive unmounted), Framewise marks
the source `unavailable`. It will **not** delete your indexed videos or face
data. Once the mount is back, click **Rescan** to resume.

## Auto-watch on network drives

File-system event watching (`inotify`/`kqueue`) does not work reliably over
CIFS/NFS. New files on network mounts will not trigger an automatic scan.
Use the **Rescan** button (or the scan-on-source-add behaviour that fires
when you first register the source).
