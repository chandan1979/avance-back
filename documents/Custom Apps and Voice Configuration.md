# Exotel Custom Apps and Voice Configuration

This guide documents the existing **Home-Loan-IVR** Custom App setup and how to use a Google Neural2 voice for its spoken prompts.

## Current setup

- The app is listed under **App Bazaar → Installed Apps → Custom Apps**.
- Its App ID is **1411166**, matching the flow ID in `EXOTEL_FLOW_URL`.
- The current flow starts with an **IVR Menu** applet.
- The IVR Menu has a **Read Text** prompt and keypad options 1 and 2, both routed to **Passthru**.
- The Exotel **Type Text** prompt editor shown in these screenshots has no language or voice selector.
- The local `.env` contains `EXOTEL_TTS_LANGUAGE=en-IN` and `EXOTEL_TTS_VOICE=en-IN-Neural2-B`. The backend currently does not pass either setting to the Exotel flow, so changing these values alone does not change what callers hear.

## Locate and open the Custom App

1. Sign in to the Exotel account that owns the app.
2. Open **App Bazaar**, then **Installed Apps**.
3. In **Custom Apps**, find **Home-Loan-IVR** (App ID **1411166**).
4. Click the pencil/edit icon for that row. Avoid the delete icon.

![Installed Custom Apps listing](./custom-apps-voice-guide-images/01-installed-custom-app.png)

## Review the existing flow

The flow editor shows the **Call Start** node connected to an **IVR Menu** applet. Click the IVR Menu applet to review its prompt and keypad routes.

![Home-Loan-IVR flow editor](./custom-apps-voice-guide-images/02-flow-editor.png)

The existing menu prompt is configured as read text. In the shown setup, key 1 and key 2 both route to Passthru. Keep these routes unchanged unless you intend to change call behavior.

![IVR Menu prompt and keypad options](./custom-apps-voice-guide-images/03-ivr-menu-applet.png)

## Configure the prompt voice

1. In the IVR Menu applet, click **edit** beside **Menu Prompt**.
2. The prompt editor offers **Type Text**, **Upload**, **Record**, and **Choose**.
3. **Type Text** uses Exotel's built-in text reading. In the current editor, it does not offer a Google Neural2 voice selector.

![Prompt editor choices](./custom-apps-voice-guide-images/04-prompt-options.png)

The Type Text screen lets you edit the words, but does not show a voice or language control. Do not expect the `.env` voice setting to affect this prompt.

![Type Text prompt editor](./custom-apps-voice-guide-images/05-type-text-prompt.png)

### Use Google Neural2 – en-IN

To use the specific Google voice **`en-IN-Neural2-B`** for a prompt:

1. Generate an audio file containing the exact prompt text using Google Cloud Text-to-Speech. Select language **`en-IN`** and voice **`en-IN-Neural2-B`**.
2. Export the audio as WAV or MP3.
3. Return to the Exotel prompt editor and choose **Upload**.
4. Upload the generated audio for this prompt. Repeat for other prompts if they should use the same voice.
5. Listen to the prompt and test a call. Save the prompt and then save the flow only after confirming the audio and keypad paths are correct.

The upload approach uses Google-generated audio; it is separate from the app's current backend settings. If the prompt text changes later, generate and upload a matching audio file again.

## Important notes

- The backend currently starts the configured Exotel flow; it does not send the `EXOTEL_TTS_VOICE` value to Exotel.
- `.env` is ignored by Git, so the local value is not part of a repository commit.
- The screenshot sequence shows the existing setup. No Exotel flow changes were made while preparing this guide.
- Keep a copy of the current prompt text/audio before editing, and place a test call after any published flow change.
