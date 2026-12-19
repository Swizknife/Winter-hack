# Evaluation video consent

| Field | Value |
|---|---|
| Owner | Member 3 |
| Consent version | `eval-2026-12-v1` |
| Rules | [docs/EVALUATION.md §2](../../docs/EVALUATION.md#2-dataset-and-consent) |

Use this form **before** recording, and only for videos in the evaluation set. It is separate from the app's own consent for user uploads. Read it aloud in the participant's language if that helps, and answer their questions before they sign.

The signed paper or photo of it stays with the member who recorded the video, **outside** the repository. Only the record in §3 goes into git.

## 1. Form (English)

**Project:** ANDAAZ SE, a student project that turns home cooking videos into written recipes.

I agree that:
1. A member of the team may record a video of me cooking, with my voice.
2. The video is used **only to test how accurate the project's software is** (evaluation).
3. The video is **not** used to train any AI model, **not** published, and **not** shown outside the four team members.
4. The video is stored privately in the team's cloud storage. It is **never** put in the code repository.
5. The video is sent to Amazon Web Services (Amazon Transcribe and Amazon Bedrock), which the team uses to process it.
6. My name and face are never written into any file in the repository. I am referred to by my initials and relation (for example "dadi").
7. I can withdraw at any time by telling the contact below. The video, its labels and every report that uses it are then deleted.

| | |
|---|---|
| Participant initials | |
| Relation to the team member | |
| Date | |
| Signature | |
| Team member (recorder) | |
| Withdrawal contact | |

## 2. फ़ॉर्म (हिंदी)

**प्रोजेक्ट:** ANDAAZ SE, एक छात्र प्रोजेक्ट जो घर पर खाना बनाने के वीडियो से लिखित रेसिपी बनाता है।

मैं सहमत हूँ कि:
1. टीम का एक सदस्य मेरी आवाज़ के साथ मेरे खाना बनाने का वीडियो रिकॉर्ड कर सकता है।
2. वीडियो का उपयोग **केवल यह जाँचने के लिए** होगा कि प्रोजेक्ट का सॉफ़्टवेयर कितना सही काम करता है।
3. वीडियो से **किसी AI मॉडल को ट्रेन नहीं** किया जाएगा, इसे **प्रकाशित नहीं** किया जाएगा, और टीम के चार सदस्यों के अलावा किसी को **नहीं दिखाया** जाएगा।
4. वीडियो टीम के निजी क्लाउड स्टोरेज में रखा जाएगा, कोड रिपॉज़िटरी में **कभी नहीं**।
5. वीडियो Amazon Web Services (Amazon Transcribe और Amazon Bedrock) को भेजा जाएगा, जिनसे टीम इसे प्रोसेस करती है।
6. मेरा नाम और चेहरा रिपॉज़िटरी की किसी फ़ाइल में नहीं लिखा जाएगा। मुझे मेरे नाम के पहले अक्षरों और रिश्ते (जैसे "दादी") से दर्शाया जाएगा।
7. मैं कभी भी नीचे दिए गए संपर्क को बताकर अपनी सहमति वापस ले सकती/सकता हूँ। तब वीडियो, उसके लेबल और उससे बनी हर रिपोर्ट हटा दी जाएगी।

## 3. Record in the repository

`backend/eval/consent/<videoId>.yaml`, one per video, written by the member who recorded it:

```yaml
videoId: v003_gajar_halwa_dadi
consentVersion: eval-2026-12-v1
signedBy: "S.K."              # initials only
date: 2026-12-20
scope: "evaluation only, no training, no publication"
withdrawalContact: M3         # a team member, never a phone number or e-mail
```

No video is labelled, uploaded to `eval/videos/` or used in any run until this file is merged.
