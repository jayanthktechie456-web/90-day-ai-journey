from google_auth_oauthlib.flow import InstalledAppFlow

# Upload + read-only channel/analytics access. No permission to edit or delete videos.
SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/yt-analytics.readonly",
]

flow = InstalledAppFlow.from_client_secrets_file(
    "client_secret.json",
    scopes=SCOPES,
)
credentials = flow.run_local_server(
    host="localhost",
    port=0,
    access_type="offline",
    prompt="consent",
)

if not credentials.refresh_token:
    raise SystemExit(
        "Google did not return a refresh token. Revoke this app's access "
        "from your Google Account and run this script again with prompt=consent."
    )

print("\nCopy these values into GitHub repository Actions secrets:")
print(f"YOUTUBE_CLIENT_ID={credentials.client_id}")
print(f"YOUTUBE_CLIENT_SECRET={credentials.client_secret}")
print(f"YOUTUBE_REFRESH_TOKEN={credentials.refresh_token}")
print("\nThe refresh token is sensitive. Do not commit it or client_secret.json.")
