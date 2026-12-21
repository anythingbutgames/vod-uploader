# Twitch VOD → YouTube uploader: setup

## How it works
Every 2 hours, GitHub checks her Twitch channel for finished past broadcasts. When it finds a new one, it downloads it and uploads it to YouTube with the title and description you set in `settings.yml`. It skips a stream that's still live and waits until it's done. It never uploads the same stream twice: it keeps a list in `uploaded.json`.

It's free: GitHub runs it on their computers, so nothing needs to be left on. It uploads one stream per run, so after a stream ends it usually shows up on YouTube within about 2 to 3 hours.

**Until Google approves your audit (step 6), automatic uploads are switched off.** Keep exporting by hand until then. Turning it on is one line (step 7).

Setup takes about 30 minutes, once. You need:
- A free GitHub account (github.com).
- The Google account that has access to her YouTube channel.

---

## 1. Make a Google Cloud project
1. Go to **console.cloud.google.com** and sign in with the Google account that has access to her YouTube channel.
2. Accept the terms if asked. At the top, click the project picker, then **New project**. Name it `VOD Uploader` and click **Create**. Make sure it's selected at the top afterward.
3. In the search bar at the top, type **YouTube Data API v3**, open it, and click **Enable**.

## 2. Set up the sign-in screen
1. In the search bar, type **Google Auth Platform** and open it. Click **Get started**.
2. **App name:** `GrubbyTinkytoot VOD Uploader`. **User support email:** your email. Click **Next**.
3. **Audience:** pick **External**. Click **Next**.
4. **Contact information:** your email. Click **Next**, tick the agreement, and click **Create**.
5. In the left menu, click **Audience**. Under **Publishing status**, click **Publish app**, then **Confirm**.
   This matters: if you skip it, the sign-in stops working after 7 days. Google may say the app needs verification. That's fine, you don't need it for this.
6. In the left menu, click **Data Access** > **Add or remove scopes**. In the filter box, type `youtube.upload`, tick **…/auth/youtube.upload**, click **Update**, then **Save**.

## 3. Make the key
1. In the left menu, click **Clients** > **Create client**.
2. **Application type:** **Web application**. Name: `VOD Uploader`.
3. Under **Authorized redirect URIs**, click **Add URI** and paste exactly:
   `https://developers.google.com/oauthplayground`
4. Click **Create**. Copy the **Client ID** and **Client secret** into a note. You'll need both.

## 4. Get the permanent sign-in code (refresh token)
1. Go to **developers.google.com/oauthplayground**.
2. Click the **gear icon** (top right). Tick **Use your own OAuth credentials**. Paste the Client ID and Client secret. Close the gear box.
3. On the left, in the box that says **Input your own scopes**, paste:
   `https://www.googleapis.com/auth/youtube.upload`
   and click **Authorize APIs**.
4. Sign in. **If it asks you to choose an account or channel, pick her channel**, not your personal one.
5. Google will say **"Google hasn't verified this app."** That's your own app, so click **Advanced** > **Go to GrubbyTinkytoot VOD Uploader (unsafe)** > **Continue** / **Allow**.
6. Back on the playground, click **Exchange authorization code for tokens**.
7. Copy the **Refresh token** (starts with `1//`) into your note.

> **If her channel didn't show up to pick in step 4:** some kinds of channel access only work inside YouTube Studio and not for apps. In that case, she does steps 4.1 to 4.7 herself on her account (about 5 minutes), and sends you the refresh token privately. Treat it like a password.

## 5. Put it on GitHub
1. Sign in at **github.com** (or sign up, free).
2. Click **+** (top right) > **New repository**. Name: `vod-uploader`. Choose **Public** (public projects get unlimited free running time; your keys stay hidden, see below). Tick **Add a README file**. Click **Create repository**.
3. Click **Add file** > **Upload files**. Drag in these 4 files from this folder: `uploader.py`, `settings.yml`, `requirements.txt`, `uploaded.json`. Click **Commit changes**.
4. Click **Add file** > **Create new file**. In the name box type exactly `.github/workflows/upload.yml` (the slashes make folders). Paste in the whole of `upload.yml` from this folder's `.github/workflows` folder. Click **Commit changes**.
5. Add your keys: **Settings** (top of the repo) > **Secrets and variables** > **Actions** > **New repository secret**. Make three, names exactly like this:
   - `GOOGLE_CLIENT_ID`: the Client ID
   - `GOOGLE_CLIENT_SECRET`: the Client secret
   - `GOOGLE_REFRESH_TOKEN`: the refresh token

   Secrets are never visible to anyone, even in a public repo.
6. **Test it:** click **Actions** at the top. If asked, click **I understand my workflows, go ahead and enable them**. Click **Upload VODs to YouTube** on the left > **Run workflow**. In the **Test** box, paste a link to one of her past broadcasts (like `https://www.twitch.tv/videos/1234567890`) and click the green **Run workflow**.
   - It takes roughly 10 to 40 minutes. A green check means it worked: the video is on her channel as **Private**. Check the title and description look right, then delete it from YouTube Studio.
   - A red X: click it, click the failed step, and send me what it says.

## 6. Ask Google to lift the private lock (the audit)
1. Go to **support.google.com/youtube/contact/yt_api_form**.
2. Pick the option for an **audit / quota extension** for your API project. You'll need your **project number**: in Google Cloud, click the project picker at the top; it's shown next to the project name.
3. Answers you can use (adjust to what the form asks):
   - **What does your app do?** "A private tool for one YouTube channel (GrubbyTinkytoot). After each of the creator's own Twitch live streams, it uploads that stream's recording to the creator's own YouTube channel, with a title and description, using videos.insert. It runs on a schedule with no user interface. Only the channel's own team uses it. It only uploads content the creator made and owns."
   - **Who are the users?** "One channel, run by the creator and their moderator. Not offered to the public."
   - **Which API features?** "videos.insert only (youtube.upload scope)."
   - **Quota needed:** say the default is enough (about 1 upload per day).
   - If it asks for a website, privacy policy or a screen recording, put the GitHub repo link and say there's no public website because it's an internal tool. If they ask follow-up questions, paste them to me and I'll help answer.
4. Submit, then wait for the email. Keep exporting by hand meanwhile.

## 7. Turn it on (after Google approves)
1. In your GitHub repo, open `settings.yml`, click the **pencil**, and set `start_date` to that day, like `start_date: "2027-01-31"`. Streams from that day on get uploaded; older ones are ignored so nothing gets doubled.
2. Click **Commit changes**. Done. It checks every 2 hours from then on.

---

## Changing things later
Everything is in `settings.yml` (pencil icon to edit): title and description templates, privacy (public / unlisted / private), tags, category, video quality, time zone. The comments in the file explain each one.

## If something goes wrong
- GitHub emails you when a run fails. Open **Actions**, click the red X, and send me the error.
- If one stream fails 3 times in a row, it skips that one and moves on. Export it by hand.
- **Sub-only VODs:** if she ever makes past broadcasts subscriber-only, the uploader can't download them.
- **2 months with no streams:** GitHub pauses schedules on repos with no activity for 60 days. Each upload counts as activity, so this only matters after a long break. If it happens, GitHub emails you, and you re-enable it on the Actions page.
- **Longest stream:** about 5 hours of run time per upload. Very long streams (8+ hours) may need `max_height: 720` in settings.
