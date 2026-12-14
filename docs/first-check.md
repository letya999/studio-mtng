# First check on Windows

Use a short clip with recognizable speech and a disposable export folder. You can finish the local-file check before setting up OBS or Google.

## 1. Check local transcription

1. Install FFmpeg on PATH when using an official release. Run the Windows x64 installer and open **studio-mtng**. If you already have a model cache, set `LWS_MODELS_DIR` before launching or let the app download the files it needs.
2. Select **Add file** and choose a 20–40 second MP3, WAV, or MP4. Use **Preview audio** and play the sample to check that your microphone was recorded. Enter a title such as **Studio first check**. Use GigaAM for Russian speech or select Parakeet for English. Turn off **Separate speakers** for this first test and select **Transcribe**.
3. Wait for the job to appear in **Library**. Click a timestamp and listen to playback. A silent recording or a recording with no recognized speech appears in **Inbox** with an error and a retry action.
4. Select **Save Markdown to a folder** and choose your test folder. The saved file should include the date and title. Restart studio-mtng and find the same entry using **Search title**.

**Inbox** shows the job percentage and processed audio time while a recording is being transcribed. Use the player slider to seek. The timer shows elapsed, total, and remaining time. An uploaded recording without a linked event appears in **Local recordings** on the calendar. Open **Settings → Diagnostics** to filter or copy the retained log.

## 2. Check recording from the tray

1. Under **Settings → Recording mode**, select **Built-in recording**. On Windows, the screen mode captures the primary display, system sound, and default microphone. For an audio-only file, select **Microphone only**.
2. Select **Start recording** in the tray. Look for the red dot on the tray icon. Record a short sample, then stop from the tray. Open the new item in **Inbox**, play **Preview audio**, and check the file with **Show recording**. The app saves built-in captures as WebM in its recordings folder.

### Optional OBS capture

1. Open OBS Studio and finish its first-run wizard. In **Tools → WebSocket Server Settings**, enable the server and authentication. In studio-mtng, select OBS under **Settings → Recording mode**. Under **OBS connection**, enter the host, port, and password. Use **Check OBS** to test the values, then **Save**. The usual port is 4455. Use a host name or IP address for OBS on another computer. Enter its locally accessible share or mounted folder so studio-mtng can open the recordings. For a local custom installation, browse to `obs64.exe`.
2. Configure the OBS scene and check which audio track contains the voices you want. Make a short OBS recording with a test partner to verify that your microphone and the other side are both audible. Use the intended scene and output folder.
3. Close OBS, then select **Start recording** from the studio-mtng tray. OBS should start with your profile. Stop from the tray. One **Recording finished** card should open with the recording time and source. Give it a test title and confirm the one-based OBS audio track when needed.
4. Use **Preview audio** to check the selected track. Leave **Separate speakers** enabled this time. Transcribe, listen to the examples in **Who is speaking?**, assign names, and select **Save speaker names**. Check that names appear on the corresponding lines and playback works. **Show recording** should locate the dated media file.

[OBS Studio WebSocket guide](https://obsproject.com/kb/remote-control-guide)

## 3. Connect one Google Workspace account

1. In a permitted Google Cloud project, enable the Google Calendar and Drive APIs. Configure the OAuth consent screen and create an OAuth client of type **Desktop app**. Download its JSON. Add the account as a test user if the OAuth project is External and in Testing.
2. In studio-mtng, open **Settings → Google accounts → Connect with JSON**. Choose the JSON and sign in with the test account in your system browser. **Use saved client** reuses the first stored client. Choose a separate JSON where an organization requires its own client. External OAuth clients in Testing can require reauthorization after seven days.
3. Select **Sync now**. Create a short test event in Google Calendar with a title, description, participants, and a meeting link. Record during that event. Check that the recording card proposes the event, displays its details, and lets you edit them before transcription. Open the same meeting in the merged calendar and verify the transcript link.
4. Under **Settings → Destinations**, add the test Drive folder once for **Recording** and once for **Transcript**. The default per-file Drive permission can limit access to existing folders. If the selected folder cannot be opened, reconnect with **Request access to existing Drive folders** where your organization permits that scope.
5. Export both files from **Library → Export files**. Check the account shown beside each folder, leave local cleanup unchecked, and open both copies in Drive. Test cleanup separately with a disposable video. After Drive verification the local video should be gone and the transcript and timestamp playback should still work.

[Desktop OAuth setup](https://developers.google.com/identity/protocols/oauth2/native-app) · [Drive permissions](https://developers.google.com/workspace/drive/api/guides/api-specific-auth)

## 4. Add the other calendars and check automation

1. Connect the other Google accounts one at a time. Confirm that each calendar has its own filter and that its Drive folders show the correct account. Under **Settings → Calendar time zones**, select the time zone for the merged grid. Each Google calendar uses its imported zone in meeting details unless you enter an override. Leave automatic refresh enabled to update one calendar every 30 seconds in turn while studio-mtng is running. The interface language is under **Appearance**.
2. For Google Meet in Chrome or Edge, open **Settings → Call detection → Meet extension folder**. In the browser extensions page, enable developer mode and load that directory as an unpacked extension. Copy the pairing key from studio-mtng and save it in the extension popup.
3. Set each client to **Observe** before enabling **Auto-record**. Test joining, waiting in a lobby, muting, minimizing, and leaving a real call in Slack, Google Meet, Zoom, and Yandex Telemost. Choose the OBS recording backend to use detection-driven automatic capture.
4. For a local agent, copy **Settings → Local MCP → Copy configuration** into the agent's MCP configuration. Ask it to call search_transcripts with the test title. Compare the returned Markdown path with **Show Markdown**.

If a step fails, note the step, the visible error text, and the file or call type. Leave account tokens and OBS passwords out of the report.
