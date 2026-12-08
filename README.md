# ReelBot: Hindi motivation reels on autopilot

Ye tool roz apne aap ek Hindi motivation reel banata hai aur aapke Instagram par post kar deta hai:

1. `scripts.json` se agli script leta hai (30 scripts pehle se likhi hain, yani ek mahine ka content)
2. AI voice mein bolwata hai (Microsoft ki free Hindi voice, `hi-IN-MadhurNeural`)
3. Pexels se free stock video laata hai. Key na ho to rangeen gradient background lagata hai
4. Bole gaye shabdon ke saath bade Hindi captions lagata hai
5. Instagram par Reel post karta hai, roz 6:37 PM IST par

**Kharcha: ₹0.** GitHub Actions, Pexels, Hindi voice aur Instagram API, sab free hain.
Claude API key optional hai: 30 scripts khatam hone ke baad ye nayi scripts likhti hai, aur iska bahut thoda kharcha hota hai.

> Setup ek baar karna hai, 30-40 minute lagenge. Computer par karna aasaan rahega.

---

## Step 1: Instagram ko Professional account banao
Instagram app → Settings → **Account type and tools** → **Switch to professional account** → **Creator** chuno. Ye free hai. Facebook Page ki zaroorat nahi hai.

## Step 2: Pexels ki free key lo (stock video ke liye)
1. https://www.pexels.com/api/ par jao, free account banao
2. **Your API Key** copy karke rakh lo

## Step 3: Instagram API token lo
1. https://developers.facebook.com par apne Facebook account se login karo → **My Apps** → **Create App**
2. Use case mein **"Manage messaging & content on Instagram"** chuno, app ka koi bhi naam do
3. App dashboard mein **Instagram → API setup with Instagram login** kholo
4. **Add account** dabao, apna Instagram account login karke jodo
5. Account ke saamne **Generate token** dabao → token copy karo. Ye `IG_ACCESS_TOKEN` hai
6. Wahin account ke saath ek number (Instagram user ID) dikhega. Ye `IG_USER_ID` hai

App ko "Live" ya review karwane ki zaroorat nahi hai. Apne khud ke account par post karne ke liye development mode kaafi hai.

## Step 4: GitHub par code daalo
1. https://github.com par free account banao
2. **New repository** banao. Naam `reelbot` rakho aur use **Public** rakho (Instagram video wahin se uthata hai; aapke passwords phir bhi chhupe rahenge)
3. **Add file → Upload files** se is folder ki saari files upload karo. `.github` folder bhi upload hona zaroori hai

## Step 5: Secrets daalo
Repo → **Settings → Secrets and variables → Actions**

**Secrets** tab mein **New repository secret** dabakar ye daalo:

| Naam | Value |
|---|---|
| `IG_USER_ID` | Step 3 wala number |
| `IG_ACCESS_TOKEN` | Step 3 wala token |
| `PEXELS_API_KEY` | Step 2 wali key |
| `GH_PAT` | (optional, par zaroori jaisa) neeche dekho |

**Variables** tab mein ye daalo:

| Naam | Value |
|---|---|
| `HANDLE` | `@aapkapage` (reel par chhota watermark) |
| `HASHTAGS` | (optional) apne hashtags |

**`GH_PAT` kyun?** Instagram token 60 din mein expire hota hai. Ye tool har run par token naya kar deta hai, lekin use GitHub mein wapas save karne ke liye ek GitHub token chahiye.
GitHub → profile photo → **Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token** → sirf `reelbot` repo chuno → Permissions mein **Secrets: Read and write** do → token copy karke `GH_PAT` naam se secret banao.

## Step 6: Test karo
Repo → **Actions** tab → (agar pooche to workflows enable karo) → **Daily reel** → **Run workflow**.
5-10 minute mein reel aapke Instagram par aa jayegi. Agar error aaye, to run kholkar laal step ka message dekho.

Har run ki reel **Actions → us run → Artifacts → reel** mein download ke liye bhi rakhi jaati hai.

---

## Badlav kaise karein

- **Post ka time:** `.github/workflows/reel.yml` mein `cron: "7 13 * * *"` badlo. Ye UTC time hai (IST se 5:30 ghante peeche). Jaise 9:07 AM IST = `37 3 * * *`
- **Din mein 2 reel:** cron ki ek aur line jodo
- **Ladki ki awaaz:** Variable `VOICE` = `hi-IN-SwaraNeural`
- **Nayi scripts:** `scripts.json` mein usi format mein jodo. `keywords` English mein likho (stock video dhoondhne ke liye)
- **Music:** `music/` folder mein royalty-free `.mp3` daalo (jaise YouTube Audio Library se). Har reel mein ek random track halki awaaz mein chalega. Copyright wale gaane mat daalna
- **Bina stock video ke (sirf text + gradient):** `PEXELS_API_KEY` mat daalo
- **Scripts khatam hone par AI se nayi likhwani hon:** `ANTHROPIC_API_KEY` secret daalo (console.anthropic.com se; ye Claude ke subscription se alag aur paid hai, par har script ka kharcha paison mein hai)

## Agar Facebook Page wala setup ho
Agar aapka Instagram ek Facebook Page se juda hai aur aapke paas Page access token hai, to Variable `IG_LOGIN` = `facebook` set karo. Tab video seedha Instagram par upload hota hai, GitHub release ki zaroorat nahi padti.

## Computer par chalana (optional)
```
pip install -r requirements.txt     # aur ffmpeg install hona chahiye
python reelbot.py preview           # sirf reel banao: out/reel.mp4
python reelbot.py preview --id 5    # koi khaas script
```
