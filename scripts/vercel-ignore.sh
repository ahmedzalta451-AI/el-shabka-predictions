#!/bin/sh
# خطوة تخطي البيلد في Vercel: كوميتات بيانات التشكيلات (data/lineups/) ولقطة الجداول (data/tables.json)
# لوحدها ما تحتاجش إعادة نشر - التشكيلات مش بتتعرض على الموقع، والجداول بتتجاب حية من المصدر أصلًا.
# خروج 0 = تخطي البيلد، خروج 1 = ابني عادي.
changed=$(git diff --name-only HEAD^ HEAD 2>/dev/null)
if [ -z "$changed" ]; then exit 1; fi
if echo "$changed" | grep -qv -e '^data/lineups/' -e '^data/tables\.json$'; then
  exit 1
fi
exit 0
