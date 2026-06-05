A local-first personal video library and intelligent media player for people who store large video collections on local disks, external drives, NAS, or SMB shares. It works like a private, offline YouTube-style library, but with AI-powered discovery, face recognition, and fast filtering without uploading videos to the cloud.

Core Concept

Build a dark-mode-only web app that scans local and network video folders, indexes metadata, generates thumbnails/previews, detects faces, and lets users organize, search, and play their videos from one clean interface.

The app should feel like:

“Plex for personal videos, but local-first, private, AI-assisted, and optimized for face-based discovery.”

Target Users

This is useful for:

People with large personal video collections.
Families storing years of videos on hard drives or NAS.
Content creators with raw footage libraries.
Small studios managing local video archives.
Users who care about privacy and do not want cloud-based face recognition.
People with SMB/NAS storage who want a better browsing experience.
Key Features
1. Local-First Video Library

The app scans videos from:

Local folders
External drives
SMB/NAS shares
User-selected directories

It should create a local media index containing:

Video title
Folder path
Duration
Resolution
Codec
File size
Date created/modified
Thumbnail
Preview frames
Detected people/faces
Tags
Watch history

The actual videos remain where they are. The app only stores metadata, thumbnails, embeddings, and indexes locally.

2. YouTube-Like Random Suggestions

Instead of forcing users to browse folders manually, the app should surface videos intelligently.

Suggestion types:

Continue watching
Recently added
Random throwback
Similar videos
Videos with the same people
Videos from the same folder
Unwatched videos
Long forgotten videos
Same date/month/year memories

This makes the app feel more alive than a normal file browser.

A strong feature name could be:

Shuffle Discovery

or

Memory Feed

3. Face Detection and People Tagging

The app scans videos in the background and extracts face snapshots.

Workflow:

Scan video frames at intervals.
Detect faces.
Cluster similar faces.
Show grouped unknown faces.
User assigns names like “Mom”, “Amit”, “Sarah”.
App links that identity to all matching face clusters.
User can filter videos by person.

Example filter:

Show me all videos where “Rahul” and “Mom” appear together.

This becomes the main differentiator.

4. Similar Face Matching

The app should allow users to manually merge or compare detected faces.

Example:

“This looks like Rahul.”
“Merge these two face groups.”
“Not the same person.”
“Find similar faces.”

This is important because face recognition will never be perfect, especially with:

Low-light videos
Side profiles
Childhood vs adult faces
Sunglasses
Motion blur
Multiple people in one scene

The product should treat AI as an assistant, not a fully automatic authority.

5. Background ML Processing

The app should have a background worker that handles expensive tasks:

Video metadata extraction
Thumbnail generation
Scene/frame sampling
Face detection
Face embedding generation
Face clustering
Duplicate/similar video detection later
Audio transcription later
Object/scene tagging later

The UI should show processing states clearly:

Pending scan
Extracting metadata
Generating thumbnails
Detecting faces
Clustering people
Ready
Failed / needs retry

This is important because large video libraries may take hours or days to process.

6. Modern Dark-Mode Interface

The UI should be dark mode only and feel premium.

Main screens:

Home feed
Library browser
People
Face review queue
Video detail page
Player
Folders / sources
Background jobs
Settings

Design direction:

Similar to YouTube, Plex, Apple TV, and Immich
Large thumbnails
Smooth hover previews
Minimal chrome
Keyboard-friendly navigation
Strong filtering and search
Suggested Product Name Ideas

Some possible names:

Viddex
LocalTube
FaceFrame
Memora
VidVault
Framewise
ReelMind
PrivateFlix
ArchiveTV
SceneVault

My preference: Framewise or VidVault.
They sound more mature than “LocalTube” and avoid sounding like a YouTube clone.

Better Positioning

Instead of describing it as only a video player, position it as:

A private AI-powered video library for local and NAS-stored videos.

Or:

A local-first media library that helps you rediscover videos by people, memories, and intelligent suggestions.

This is stronger because the value is not just playback. The real value is discovery and organization.

MVP Scope

For the first version, keep it focused.

MVP Features
Add local folder source
Add SMB folder source
Scan videos
Extract metadata using FFmpeg
Generate thumbnails
Web-based video player
Random suggestions
Background job queue
Face detection from sampled frames
Face clustering
Manual person naming
Filter videos by person
Dark-mode UI
Avoid in MVP
Full transcoding
Mobile apps
Cloud sync
Multi-user permissions
Advanced recommendations
Audio transcription
Scene detection
Object recognition
Public sharing

Transcoding should stay future-plan because it can become a deep rabbit hole.

Future Features

Once the MVP is solid:

Live transcoding for unsupported codecs
Hardware acceleration support
Subtitle extraction
Audio transcription
Semantic search: “beach trip”, “birthday”, “car video”
Object detection
Scene detection
Duplicate video detection
Auto albums
Timeline view
Map view using GPS metadata
Multi-user support
Mobile companion app
Remote streaming via secure tunnel
Smart collections
Backup health monitoring
Suggested Technical Architecture

Since this is local-first, I would avoid cloud dependencies.

Frontend
Next.js or Vite React
Tailwind CSS
shadcn/ui
TanStack Query
Video.js or native HTML5 player initially
Backend
Node.js/NestJS or Python FastAPI
SQLite for local metadata
Prisma or Drizzle ORM
BullMQ/Redis only if running as a server app
For a simpler local app, use SQLite-backed job tables
Media Processing
FFmpeg / FFprobe for metadata, thumbnails, previews
Background worker for scan jobs
File watcher for library changes
ML

Potential stack:

Python worker for ML tasks
OpenCV for frame extraction
InsightFace / FaceNet-style embeddings
ONNX Runtime for local inference
FAISS or SQLite vector extension for similarity search
Storage

Store locally:

SQLite database
Thumbnail cache
Face crop images
Face embeddings
Video metadata
Job status

Do not copy the original video files unless the user explicitly asks for import mode.

Main Product Differentiator

The strongest differentiator is not “local video player.” There are many of those.

The real differentiator is:

Private face-aware video discovery for local and NAS video libraries.

That is the feature that makes it useful and defensible.

Refined One-Liner

Framewise is a local-first, dark-mode video library that scans your local and NAS videos, detects people privately on-device, and helps you rediscover videos through smart suggestions, face search, and fast playback.

Refined Feature List
Local-first video indexing
Local folder and SMB/NAS source scanning
YouTube-like random video suggestions
Private on-device face detection
Manual person naming
Similar-face matching and merging
People-based video filtering
Background ML processing
Thumbnail and preview generation
Modern dark-mode-only web UI
Future support for streaming and transcoding