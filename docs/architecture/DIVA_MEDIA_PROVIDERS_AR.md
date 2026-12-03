# طبقة وسائط DIVA — المزودون المجانيون والمفتوحو المصدر

**التاريخ:** 2026-11-18
**النطاق:** كيف تولّد DIVA صورة وصوتًا وفيديو فعليًا، وأي نموذج يخدم كل طلب.
**الكود:** `core/agent-orchestrator/app/media/` + `app/media_tools.py`.

## 1) المبدأ

كل طلب وسائط يمر عبر **سلسلة مزودين** مرتبة في الإعدادات. الترتيب الافتراضي يبدأ
بمزود مجاني أو مفتوح المصدر، ثم ينتقل إلى التالي تلقائيًا عند الفشل أو استهلاك
الحد اليومي. لا يستطيع النموذج اختيار المزود أو تجاوز الحد؛ القرار من الخادم فقط.

```
image  : pollinations → flux_space → gemini_image
video  : ltx_space → gemini_video            (صورة→فيديو: ltx2_image_to_video → gemini_video)
tts    : gemini_tts → edge_tts → piper
stt    : local_whisper → gemini_transcribe → groq_whisper
vision : gemini_vision → ollama_vision
```

## 2) المسح: النماذج المجانية والمفتوحة

### الصور
| النموذج | الترخيص | الاستضافة المجانية | الحالة عندنا |
|---|---|---|---|
| FLUX.1-schnell | Apache-2.0 | HF Space `black-forest-labs/FLUX.1-schnell` (بلا مفتاح) | ✅ يعمل (~4 ثوانٍ، 768×768) |
| SANA | NVIDIA Open Model | Pollinations.ai (بلا مفتاح) | ✅ يعمل (~1–6 ثوانٍ، حتى 1024) |
| Gemini Flash Image (nano-banana) | مغلق | Gemini API | ⚠️ الحصة المجانية = 0 طلب/يوم لهذا المفتاح |
| Cloudflare Workers AI FLUX | Apache-2.0 | 10k neurons/يوم | يحتاج حساب Cloudflare مجاني + توكن |

### الفيديو
| النموذج | الترخيص | الاستضافة المجانية | الحالة عندنا |
|---|---|---|---|
| LTX-Video (distilled) | Open weights | HF Space `Lightricks/ltx-video-distilled` | ✅ يعمل عندما تتاح حصة ZeroGPU |
| LTX-2 (distilled) | Open weights | HF Space `Lightricks/LTX-2-3` | صورة→فيديو، يحتاج توكن HF |
| Wan 2.1 / 2.2 | Apache-2.0 | HF Spaces (ZeroGPU) / ModelScope API | يحتاج توكن HF أو ModelScope |
| CogVideoX / HunyuanVideo | Open weights | HF Spaces | يحتاج ZeroGPU |
| Gemini Omni / Veo | مغلق | Gemini API | حصة مجانية = 0، مدفوع |

**الحقيقة المهمة:** مساحات الفيديو المجانية كلها على ZeroGPU، والحصة المجانية
المجهولة الهوية (بلا توكن) صغيرة جدًا وتُستهلك بعد أول مقطع. لذلك **الفيديو يحتاج
توكن Hugging Face مجاني** (بدون بطاقة) ليعمل بشكل متكرر. الصورة لا تحتاج شيئًا.

### الصوت (TTS)
| النموذج | الترخيص | الاستضافة | الحالة |
|---|---|---|---|
| Gemini TTS (3.8-flash-tts) | مغلق | Gemini API (حصة مجانية) | ✅ يعمل بالعربية (~4–8 ثوانٍ) |
| Edge Neural TTS | خدمة مجانية | Microsoft Edge | ✅ يعمل، أصوات مصرية/سعودية/إماراتية |
| Piper | MIT | محلي على CPU | جاهز كمسار اختياري عند تثبيت الصوت |
| XTTS-v2 (Coqui) | CPML | محلي (يحتاج GPU للسرعة) | لم يُثبّت: ثقيل على 4 أنوية |
| CosyVoice2 | Apache-2.0 | SiliconFlow (مجاني بحدود) | يحتاج مفتاح |

### تفريغ الصوت (STT)
| النموذج | الترخيص | الحالة |
|---|---|---|
| faster-whisper `small` (int8, CPU) | MIT | ✅ يعمل محليًا بلا إنترنت (~6 ثوانٍ لـ5.6 ثانية صوت) |
| Whisper large-v3-turbo على Groq | MIT | جاهز عند توفير مفتاح Groq مجاني |
| Gemini 3.5-transcribe | مغلق | ✅ يعمل، مسار احتياطي |

### الرؤية (فهم الصور)
| النموذج | الترخيص | الحالة |
|---|---|---|
| Qwen2.5-VL (Ollama) | Apache-2.0 | تنزيل جارٍ؛ احتياطي محلي |
| Gemini flash-lite | مغلق | ✅ يعمل (حصة مجانية) — المسار الأساسي |

## 3) ما تم التحقق منه فعليًا (2026-11-18)

```
IMAGE  pollinations · sana            .jpg  6.1s
TTS    gemini_tts · gemini-3.8-flash  .mp3  8.1s
STT    local_whisper · small          ~6.3s  «أهلا بك يا باسل أنا ديفا…»
VISION gemini-3.1-flash-lite          10.1s  وصف عربي دقيق للصورة
AGENT  DIVA عبر /v1/agent/run         أنشأت صورة وأعادت MEDIA_FILE صحيح
VOICE  DIVA عبر /v1/agent/run         أنشأت mp3 وأعادت MEDIA_FILE صحيح
```
الفيديو: نجح فعليًا مرة واحدة (704×512، 1.9 ثانية، 3 ثوانٍ توليد) ثم استُهلكت
حصة ZeroGPU المجهولة، والخطأ الآن واضح ويطلب التوكن.

## 4) تشغيل الفيديو (خطوة واحدة)

1. أنشئ توكن قراءة مجانيًا: https://huggingface.co/settings/tokens (بدون بطاقة).
2. اكتبه في `~/.config/bixoheroai/hf.env`:
   ```bash
   BIXOHEROAI_HF_TOKEN=hf_xxxxxxxxxxxxxxxxx
   ```
3. `systemctl --user restart bixoheroai-agent-orchestrator.service`

الملف يُقرأ تلقائيًا (drop-in `72-diva-media.conf`)، وهو مستثنى من المستودع.

## 5) الإعدادات

| المتغير | الافتراضي | الوظيفة |
|---|---|---|
| `BIXOHEROAI_MEDIA_IMAGE_PROVIDERS` | `pollinations,flux_space,gemini_image` | ترتيب مزودي الصور |
| `BIXOHEROAI_MEDIA_VIDEO_PROVIDERS` | `ltx_space,gemini_video` | نص→فيديو |
| `BIXOHEROAI_MEDIA_VIDEO_IMAGE_PROVIDERS` | `ltx2_image_to_video,gemini_video` | صورة→فيديو |
| `BIXOHEROAI_MEDIA_TTS_PROVIDERS` | `gemini_tts,edge_tts,piper` | الصوت |
| `BIXOHEROAI_MEDIA_STT_PROVIDERS` | `local_whisper,gemini_transcribe,groq_whisper` | التفريغ |
| `BIXOHEROAI_MEDIA_VISION_PROVIDERS` | `gemini_vision,ollama_vision` | فهم الصور |
| `BIXOHEROAI_MEDIA_DAILY_LIMITS` | `pollinations=200,flux_space=60,ltx_space=40,…` | سقف يومي لكل مزود (`0` = معطّل) |
| `BIXOHEROAI_MEDIA_WHISPER_MODEL` | `small` | حجم نموذج whisper المحلي |
| `BIXOHEROAI_HF_TOKEN` | فارغ | توكن Hugging Face المجاني |

العدّاد اليومي يُخزَّن في `library/media/.provider-usage.json`، وسجل التدقيق في
`library/media/.audit.jsonl` (بلا نص المستخدم، فقط المزود والناتج).

## 6) أدوات DIVA

| الأداة | الوظيفة |
|---|---|
| `diva_generate_image` | صورة من نص |
| `diva_edit_image` | تعديل صورة (Gemini فقط حاليًا) |
| `diva_generate_video` | فيديو نصي أو تحريك صورة (0.5–10 ثانية) |
| `diva_generate_voice` | تعليق صوتي MP3 |
| `diva_transcribe_audio` | تفريغ رسالة صوتية |
| `diva_describe_image` | قراءة صورة ووصفها |

## 7) الخصوصية والحدود

- المخرجات داخل `library/media/generated/<scope>/` لكل حساب، بلا روابط رمزية وبلا استبدال.
- مزودو السحابة يستلمون الوصف/الصوت/الصورة المرسلة فقط؛ لا تُرسل ذاكرة ولا بيانات عملاء.
- لا أدوات نشر أو مراسلة خارجية لـDIVA؛ طلب النشر يحتاج موافقة المالك.
- صيغة التعديل على الصور تتطلب Gemini (حصته مدفوعة حاليًا)، لذا التعديل غير متاح افتراضيًا.
