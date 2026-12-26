# Install MediaVideo

Do this once on each computer, Mac or Windows. No typing in Terminal is needed.

**You need**
- a GitHub account that can open this repository (it is private)
- the Google account that holds the `Mayas Aesthetic Center` folder
- internet for the first start

## Windows: the quick way
1. Get the file **`Install-Windows.bat`** (it can be shared by itself, for example through Google Drive).
2. Double-click it. If Windows shows a blue "Windows protected your PC" window, choose **More info > Run anyway**.
3. Choose **Yes** if Windows asks for permission. Sign in to GitHub when the window opens.

It installs Git, Python and Google Drive if they are missing, gets MediaVideo, puts an icon on the desktop and starts it. Then continue with step 3 below. To update later, double-click the same file again.

The repository is private. To let someone else install it, first invite their GitHub account: **Settings > Collaborators > Add people** on the repository page.

For a Mac, or to do it by hand on Windows, use the steps below.

## 1. Get MediaVideo with GitHub Desktop
1. Install [GitHub Desktop](https://desktop.github.com) and sign in.
2. Choose **File > Clone repository**, pick **MediaVideo** and press **Clone**.

It is now in `Documents/GitHub/MediaVideo`, unless you chose another place. To open that folder, choose **Repository > Show in Finder** (Mac) or **Show in Explorer** (Windows).

## 2. Start it

### Mac
1. Install Python from [python.org/downloads](https://www.python.org/downloads/) if you do not have it (3.9 or newer).
2. In the MediaVideo folder, double-click **`Start-Mac.command`**.
3. If macOS stops the file: **System Settings > Privacy & Security**, scroll down, **Open Anyway**.
4. If the Mac asks whether Terminal may use your Documents or Google Drive files, choose **Allow**.

### Windows
1. In the MediaVideo folder, double-click **`Start-Windows.bat`**.
2. If Python is missing, it is installed for you. Wait until that is finished.

The first start takes about a minute. Then your browser opens at <http://127.0.0.1:8765>. Keep the small Terminal or black window open while you work. Close it to stop MediaVideo.

## 3. Connect Google Drive
1. Install [Google Drive for desktop](https://www.google.com/drive/download/) and sign in with the account that holds the `Mayas Aesthetic Center` folder. Use the **same account on every computer**.
2. In MediaVideo, create or open a video, then open **Watch folder** and choose that account under **Google Drive account**.
3. Open **Your computers** and press **Check Google Drive now**. When a second computer is ready, it appears in the list.

| Folder in Google Drive | What it is for |
|---|---|
| `1_Raw_Upload` | Put raw videos here |
| `2_Ready_to_Post` | Finished videos, covers and post texts |
| `3_For_Claude_Review` | Check copies for Claude |
| `4_MediaVideo_Projects` | Projects shared between your computers. Do not change anything here by hand. |

**Close the old Mayas Auto Promo app** on every computer. If both work in the same folder, videos can be made twice.

## 4. Optional
- **ElevenLabs voice:** open **Voice > Voice settings** and paste your API key. Do this on each computer, because keys are never shared. Without a key, the free Microsoft voices are used.
- **Claude checks your videos:** in a Claude chat that has your Google Drive, write *"Check my newest video in 3_For_Claude_Review"*. Corrections appear in MediaVideo under **Final check**.
- **Promos without pressing anything:** open **Watch folder > Settings** and switch on **Start by itself when a new video arrives**.

## Update
1. Close MediaVideo.
2. In GitHub Desktop, press **Fetch origin**, then **Pull origin**.
3. Start MediaVideo again.

Update all your computers, so they run the same version. Projects, videos and settings are not touched.

The **Update now** button inside MediaVideo does the same, but only if Git itself is installed and signed in to GitHub. If it shows an error, use the steps above.

## If something does not work

| Problem | What to do |
|---|---|
| "MediaVideo needs Python 3.9 or newer" | Install Python from [python.org/downloads](https://www.python.org/downloads/). On Windows, tick **Add python.exe to PATH**. Then start again. |
| "The parts could not be installed" | Check the internet connection and start again. |
| The browser does not open | Open <http://127.0.0.1:8765> yourself. If that does not work, look in the small window: it shows the right address. |
| "Google Drive is not open on this computer" | Open Google Drive for desktop and sign in. On a Mac, also look in **System Settings > Privacy & Security > Files and Folders** and allow Google Drive for Terminal. |
| The wrong Google account is used | **Watch folder > Google Drive account**: choose the right one. |
| Projects from the other computer are missing | Check that both use the same account and version. Wait until Google Drive has finished uploading, then press **Check Google Drive now**. |
| GitHub asks for a password in Terminal | Do not use Terminal. Clone and pull with GitHub Desktop. |

## Remove MediaVideo
Delete the cloned folder. Your projects, settings and finished videos are in a separate folder called `MediaVideo` in your user folder. **Save the videos you want to keep before you delete that one.** Files in Google Drive stay there.
