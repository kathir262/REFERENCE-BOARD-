# Publishing RefPad on Google Play

Everything needed for the Play Console, ready to copy. RefPad is **free, with no ads, no in-app purchases,
no accounts, no analytics and no Internet permission**.

| File | Use it for |
|---|---|
| `icon-512.png` | Store listing → App icon (512 × 512) |
| `feature-graphic-1024x500.png` | Store listing → Feature graphic |
| `screenshots/1-board.png` … `4-floating-window.png` | Store listing → 7-inch and 10-inch tablet screenshots (2560 × 1440, 16:9) |
| `screenshots/phone-1-board.png` … `phone-3-pdf-reader.png` | Store listing → Phone screenshots (1440 × 2560, 9:16) |
| `CREDITS.md` | Sources of the public-domain (CC0) artworks shown in the screenshots |
| `../docs/privacy-policy.html` | Privacy policy page (must be hosted at a public URL, see step 2) |
| `android/app/build/outputs/bundle/playRelease/app-play-release.aab` | The file you upload (built with `gradlew bundlePlayRelease`) |

---

## 1. Your private key (done)

The private key already exists: `android/refpad-release.jks` with `android/keystore.properties` (made with
`tools/make_android_key.py`, both git-ignored). It signs the website APK and the Play upload file, so use it as
the **upload key** in the Play Console. **Back up both files and the password somewhere safe** (not in the repo).

Play App Signing: Google re-signs the app with its own key. Copies installed from the website keep working and
updating from the website, but Android sees the Play copy as signed differently, so switching a device from the
website copy to the Play copy means uninstalling first (export boards you need). To avoid that, choose
"Use my own key" in Play App Signing and give it this same key.

## 2. Privacy policy (done)

Hosted on the website: **https://huashijie-pro.vercel.app/apps/refpad-privacy.html** (a copy of
`docs/privacy-policy.html`; after changing that file, copy it to `apps/refpad-privacy.html` in the website repo and
push). Support / contact email for the policy and the Play listing: **sarojatechapp@gmail.com**.

The same policy text is also inside the app (menu ⋮ → **Privacy policy**).

## 3. Build the upload file

```bash
cd android
gradlew bundlePlayRelease
```

Upload `android/app/build/outputs/bundle/playRelease/app-play-release.aab` (a copy of the current one is
`dist/RefPad-1.3.6-play.aab`). The build already:
- targets **Android 16 (API 36)**, which Google Play requires for new apps since 31 August 2026,
- is optimised with R8 and includes a baseline profile (Play pre-compiles the app for smooth first launch),
- has no Internet permission and no self-updating (Play forbids apps that update themselves; only the website
  APK has the in-app updater),
- is version **1.3.6 (versionCode 9)**. Increase `versionCode` in `android/app/build.gradle` for every upload.

## 4. Play Console answers

**Create app**
- App name: `RefPad: Reference Board`
- Default language: English
- App or game: **App** · Free or paid: **Free**

**App content**
- Privacy policy: your URL from step 2
- Ads: **No, my app does not contain ads**
- App access: **All functionality is available without special access**
- Content rating (IARC questionnaire): category **Utility, Productivity, Communication or other**; answer **No** to
  every question (no violence, no user-to-user sharing, no purchases, no location). Expected rating: *Everyone / PEGI 3*.
- Target audience: choose **13 and over** (choosing under-13 adds Families-programme requirements you do not need).
- News app: **No** · Government app: **No** · Financial features: **None** · Health: **None**
- Data safety:
  - Does your app collect or share any of the required user data types? **No**
  - (The form then marks the app as *No data collected* and *No data shared*.)
- Foreground service permissions → **Special use**:
  - Description: *"RefPad shows a floating reference-image window on top of drawing apps while the artist draws.
    A foreground service with a visible notification keeps this window alive when the user switches to their
    drawing app. It only runs after the user taps 'Float over other apps', and the notification lets them close it."*
  - If asked for a video: record the screen while opening RefPad → tapping the float button → switching to a
    drawing app → closing the window from the notification (Samsung screen recorder works fine).

**Store listing**
- App category: **Art & Design** · Tags: drawing, reference, art
- Short description (77 characters):

  > Reference board, gesture timer & PDF reader that floats over your drawing app

- Full description:

  > RefPad keeps your references right next to your art.
  >
  > **Reference board** — Drop in photos, folders or PDF pages and arrange them on an endless board. Pinch to zoom, drag to move, resize from the corner, flip, rotate, view in black & white, copy and paste. Your board is saved automatically.
  >
  > **Float over any drawing app** — Open the board in a small floating window on top of Clip Studio Paint, ibisPaint, Infinite Painter, Krita or any other app. Move it, resize it, make it see-through, or shrink it to a bubble.
  >
  > **Gesture practice** — Timed figure-drawing sessions from your images or a whole PDF pose book: 30 seconds to 10 minutes per pose, swipe between poses, flip and greyscale to check your drawing.
  >
  > **PDF reader** — Read art books and tutorials with smooth scrolling and sharp zoom. Even huge books open instantly because pages load as you scroll. Send any page to your board or start a practice session from it.
  >
  > **Light and private** — Completely free, no ads, no accounts, no tracking. RefPad has no Internet access, so your files never leave your tablet.

- Graphics: upload `icon-512.png` and `feature-graphic-1024x500.png`.
- Screenshots: `screenshots/1-…` to `4-…` go in the **tablet** slots and `screenshots/phone-…` in the **phone**
  slot (Play needs at least 2 phone screenshots). They use only public-domain museum art
  (see `CREDITS.md`) and deliberately avoid nudity, which Play reviews strictly even in classical art.
  Never use pages from commercial art books in store images.

## 5. Testing before production

Personal developer accounts created after November 2023 must run a **closed test with at least 12 testers for
14 days** before they can publish to production. Upload the AAB to *Testing → Closed testing*, add your testers'
Google accounts, and apply for production access after the 14 days.
