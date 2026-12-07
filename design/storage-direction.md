# Object storage direction

Status: deployment direction agreed on 6 December 2026; implementation proposed. Azure is the preferred future cloud host. The operator prefers a self-hosted storage service alongside the application on the same VM, preserving the ability to move to another host. The deployed application still uses its persistent file volumes; an object-storage adapter and migration have not been implemented. [Acceptance criteria: WS-13](stories/workspace.md#ws-13--host-portable-object-storage-alongside-the-application-proposed)

## Recommended boundary

Use PostgreSQL for application identity, relationships, workflow revisions, approvals, execution state and validated structured documents. Keep source PDFs, downloaded evidence, attachments, report binaries and immutable result archives in blob storage. A JSON document that is an original provider response can still be evidence; its extension alone does not decide which storage owns it.

Use **Garage** as a self-hosted object-storage service in the same Docker Compose deployment as the application, PostgreSQL, proxy and operator tools. The proposed topology is the same inside the Mac's Linux VM and a future Azure Linux VM. Azure supplies compute and persistent disks; the application does not require an Azure storage account or an AWS account for this path. The worker retains its separately installed service boundary.

Access storage through one backend-owned `BlobStore` interface, initially implemented with an S3-compatible client pointed at Garage's private service endpoint. S3 compatibility describes the API used between the backend and Garage; it does not require Amazon's hosted service. The database references stable object keys, sizes and SHA-256 digests, not local absolute paths or deployment-specific URLs. Endpoint, bucket and credentials are deployment configuration. Domain services do not import provider SDKs directly.

If a managed service becomes desirable later, it is an explicit adapter and data-migration choice. For example, Azure Blob Storage exposes its own API and client libraries; an Azure adapter can implement the same application interface. It is not assumed to work by substituting its endpoint into the Garage client. No managed service is required by the initial design. [Azure Blob Storage interfaces](https://learn.microsoft.com/en-us/azure/storage/blobs/storage-blobs-introduction)

Garage documents the GET, HEAD, PUT, listing and multipart operations needed for these objects. Its S3-focused scope fits the proposed service. Verify the required operations against its [compatibility matrix](https://garagehq.deuxfleurs.fr/documentation/reference-manual/s3-compatibility/) and the pinned release; compatibility is not a claim that every S3 feature is interchangeable. The [single-node quick start](https://garagehq.deuxfleurs.fr/documentation/quick-start/) explicitly warns that a single node lacks redundancy and is not its production recommendation. The proposed initial same-VM topology therefore has a shared failure point: losing the VM can affect the app, database and files together. It requires backups outside that VM and a tested restore. Multiple containers or several Garage processes on the same VM do not provide independent host redundancy. Follow the [cluster guide](https://garagehq.deuxfleurs.fr/documentation/cookbook/real-world/) across independent hosts if availability requirements later demand it.

## Same-VM deployment

```mermaid
flowchart LR
  subgraph VM[Linux VM: local Mac, Azure or another host]
    API[FastAPI] --> DB[(PostgreSQL)]
    API --> STORE[BlobStore adapter]
    STORE --> GARAGE[Garage container]
    GARAGE --> DISK[(Persistent data and metadata volumes)]
  end
  VM -. matched backup .-> BACKUP[Backup storage outside this VM]
```

Garage's storage and administration endpoints remain private. Users download evidence through the backend's authorization. Container recreation reuses persistent volumes; migration to a new host restores both PostgreSQL and objects at the same recovery point. This preserves the existing separation between data, deployable source and worker credentials.

The open-source MinIO server repository was archived on 25 April 2026. It is therefore not the default for a new community-supported deployment. This observation concerns the archived open-source repository, not the status of every commercial MinIO offering. [MinIO repository](https://github.com/minio/minio)

## Required adapter behavior

- Store original bytes under stable, content-addressed keys and retain their verified digest and size.
- Read and stream through the backend's existing authorization. Do not expose a public writable bucket or give the model storage credentials.
- Preserve atomic publication semantics: upload and verify complete objects before committing database references. A failed database transaction may leave an unreferenced object, never a committed reference to incomplete bytes.
- Materialize an isolated directory when a financial validator or agent needs relative file paths. The materialized directory is a working copy, not the canonical object store.
- Treat local filesystem and S3 implementations as explicit adapters; a path join in a feature should not choose infrastructure.
- Verify existence, expected digest, size limits and safe archive paths during both upload and retrieval.
- Test credential failure, unavailable storage, duplicate content, interrupted upload, missing objects and recovery before switching reads to the new store.

## Migration and acceptance gate

1. Inventory every referenced attachment, valuation artifact and result archive; record relative path, object key, size and digest in a migration manifest.
2. Copy existing bytes without modifying the originals. Read each copied object back and verify its digest.
3. Back up the database and both the old file store and the new object inventory at one cutover point.
4. Enable the S3 adapter only after every referenced object has a verified target. Retain the old source volumes through a demonstrated restore.
5. Exercise Hub attachment downloads, linked Hub evidence, valuation record loading, stage execution, callback replay and report downloads against the chosen endpoint.
6. Rehearse the same deployment and client operations on the chosen Azure Linux VM architecture, then prove restore into a clean host. If a different storage provider is selected later, test its adapter separately before copying and switching any data.

Object storage does not replace PostgreSQL transactions, the worker's private spool, or backups. The same-VM deployment remains the initial direction on Azure as well as locally. Verify image availability for ARM64 and the selected cloud architecture, persistent-disk behavior, networking and restore before calling a new host deployment supported.
