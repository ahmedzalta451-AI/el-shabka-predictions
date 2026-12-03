# EL SHABKA — توقعات الماتشات (FastAPI)

موديل إحصائي بيتوقع احتمالات فوز/تعادل/خسارة لأي ماتش، مدرّب على **43,056 ماتش** من
**20 دوري** (بيانات [football-data.co.uk](https://www.football-data.co.uk/)، آخر تحديث 30 نوفمبر 2026).

- **الصفحة:** `/` — تختار فريقين من 530 فريق في 20 دوري وتطلع الاحتمالات فورًا.
- **الـ API:**
  - `GET /api/health` — حالة الموديل
  - `GET /api/teams` — كل الفرق
  - `POST /api/predict` — `{"home": "Barcelona", "away": "Man City"}`

## الستاك

FastAPI + numpy. الاحتمالات بتتحسب من أوزان Logistic Regression محفوظة في
`model/logreg_weights.json` (مصفوفة أوزان + متوسط + انحراف)، فمفيش scikit-learn وقت التشغيل.

## التقييم (على بيانات ما اتدربش عليها)

| الموديل | Log loss | الدقة |
| --- | --- | --- |
| نسب الدوري (baseline) | 1.073 | 44% |
| **Logistic Regression** | **1.005** | **50%** |
| Gradient Boosting | 1.006 | 51% |
| المراهنات (مرجع) | 0.987 | 52% |

قريب من المراهنات، ومش بيغلبها. الأرقام احتمالات، مش ضمان.

## التشغيل محليًا

```bash
pip install -r requirements.txt
uvicorn shabka_api:app --reload
# http://127.0.0.1:8000
```

أو بـ Docker:

```bash
docker build -t el-shabka .
docker run -p 7860:7860 el-shabka
```

## النشر

- **Render:** الريبو فيه `render.yaml` — Render بيقراه لوحده (خطة مجانية).
- **Hugging Face Spaces:** الـ Dockerfile جاهز (بورت 7860)، بس Docker Spaces محتاج خطة PRO.

## ملاحظات على البيانات

- دوري أبطال أوروبا مش في البيانات: توقعات ماتشات الأبطال مبنية على فورمة الفريقين المحلية + Elo.
- فرق مش مغطاة بترجع "بيانات غير كافية" بدل تخمين.
- المشروع الكامل (سكربتات التحميل والتدريب + دفتر Jupyter بالعربي) مع صاحب الحساب.
