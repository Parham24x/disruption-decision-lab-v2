<p align="center">
  <img src="docs/assets/social-banner.png" alt="Disruption Decision Lab v2" width="100%">
</p>

<p align="center">
  <a href="https://github.com/Parham24x/disruption-decision-lab-v2/actions/workflows/ci.yml"><img src="https://github.com/Parham24x/disruption-decision-lab-v2/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <img src="https://img.shields.io/badge/Python-3.11%2B-blue" alt="Python 3.11+">
  <img src="https://img.shields.io/badge/License-MIT-green" alt="License: MIT">
  <img src="https://img.shields.io/badge/Data-synthetic-orange" alt="Synthetic data">
</p>

# آزمایشگاه تصمیم‌گیری اختلال — نسخهٔ ۲

پیام‌های عملیاتی مربوط به اختلال (فارسی یا انگلیسی) معمولاً بدون ساختار می‌رسند: مسیر مسدود است، یک خودرو خراب شده، تقاضا ناگهان بالا رفته است. این پروژه چنین پیامی را به یک **سیگنال احتمالی** اختلال تبدیل می‌کند، پلن‌های بازیابی **پارامتری** برای یک شبکهٔ لجستیک کوچک تولید می‌کند، آن‌ها را با شبیه‌سازی رویدادگسستهٔ تصادفی ارزیابی می‌کند و در نهایت یک گیت کنترل‌ریسک قطعی اعمال می‌کند که یا پلن امن را خودکار تأیید می‌کند یا تصمیم را به انسان ارجاع می‌دهد. ادعای قابل‌دفاع پروژه، خودکارسازی انتخابی و قابل‌ممیزی تصمیم‌های اختلال تحت یک بودجهٔ ریسک مشخص است — نه صحت‌سنجی صنعتی و نه ادعای «اولین در جهان».

```mermaid
flowchart LR
    MSG["پیام فارسی/انگلیسی"] --> PARSER["پارسر قاعده‌ای"]
    PARSER --> SIGNAL["سیگنال احتمالی"]
    SIGNAL --> SCEN["سناریوهای همبسته (CRN)"]
    SIGNAL --> PLANNER["پلنر پارامتری + حل‌کننده"]
    PLANNER --> SIM["شبیه‌سازی SimPy"]
    SCEN --> SIM
    SIM --> PARETO["مرز پارتو"]
    PARETO --> GATE["گیت ریسک"]
    GATE -->|auto_approve| EXEC["اجرای پلن"]
    GATE -->|human_review| HUMAN["تصمیم انسان"]
    HUMAN -->|approve| EXEC
```

## شروع سریع

```bash
python -m pip install -e ".[dev]"
python -m disruption_lab.cli demo --message-file examples/message_fa.txt --network examples/network.json --reps 500 --seed 42
python -m disruption_lab.cli demo --message-file examples/message_en.txt --network examples/network.json --reps 500 --seed 42
python -m disruption_lab.cli parser-eval
python -m disruption_lab.cli calibrate
python -m disruption_lab.cli benchmark --scenarios 200 --reps 300 --seed 123
python -m pytest -q
python -m ruff check src tests
```

## ورودی و خروجی نمونه

ورودی (`examples/message_fa.txt`):

```text
مسیر فروشگاه ب به دلیل ترافیک سنگین حدود شش ساعت مسدود است و وضعیت شدید گزارش شده است.
```

خروجی واقعی اجرا (بذر ۴۲، ۵۰۰ تکرار):

- سیگنال: احتمال `route_blockage` حدود ۰٫۸۲، فروشگاه متاثر `B`، مدت حدود ۶ ساعت، شدت ۰٫۸۵.
- پلن‌های ارزیابی‌شده: ۱۴ پلن (wait / reroute / backup / split / combined / solver).
- گیت: `human_review` با پلن منتخب `solver_ortools`؛ چون حتی بهترین پلن تحت تقاضای تصادفی مقداری تقاضای برآورده‌نشده دارد و بودجهٔ آن صفر است، تأیید انسان لازم می‌شود.

## نتایج بنچمارک

همهٔ اعداد زیر توسط کد در `results/` تولید شده‌اند (دادهٔ مصنوعی؛ هیچ مدل زندهٔ LLM/Jev استفاده نشده است):

| arm | mean cost | 95% CI | service | CVaR95 | regret | unsafe auto | escalation |
|---|---:|---|---:|---:|---:|---:|---:|
| heuristic_only | 1992.7 | [1942.3, 2042.0] | 0.311 | 4.29 | 1414.7 | 1.000 | 0.000 |
| parser_heuristic | 1981.8 | [1932.3, 2031.9] | 0.311 | 3.50 | 1403.8 | 1.000 | 0.000 |
| deterministic_opt_only | 1993.3 | [1943.5, 2042.8] | 0.311 | 4.30 | 1415.2 | 1.000 | 0.000 |
| parser_sim_no_gate | 1842.7 | [1814.2, 1870.3] | 0.311 | 1.13 | 1264.7 | 1.000 | 0.000 |
| parser_opt_sim_no_gate | 578.0 | [549.5, 606.7] | 0.932 | 1.36 | 0.0 | 1.000 | 0.000 |
| full_system_gate | 578.0 | [549.5, 606.7] | 0.932 | 1.36 | 0.0 | 0.000 | 1.000 |
| oracle_upper_bound | 578.0 | [549.5, 606.7] | 0.932 | 1.36 | 0.0 | 1.000 | 0.000 |

معیارهای پارسر روی بخش نگه‌داشته‌شدهٔ `test`: دقت فارسی ۰٫۸۳۳ و انگلیسی ۰٫۸۳۳ (هر کدام ۱۲ پیام)؛ جزئیات کامل با دستور `parser-eval`.

## محدودیت‌ها

داده‌ها مصنوعی و پارامترهای شبکهٔ نمونه دلخواه‌اند؛ هیچ صحت‌سنجی صنعتی انجام نشده است. پارسر قاعده‌ای محدودیت کلیدواژه دارد و شبیه‌سازی ساده‌سازی‌هایی (مثل نبود مسیر برگشت خودرو) دارد. در بنچمارک، گیت در همهٔ اپیزودها به انسان ارجاع داد چون بودجهٔ «تقاضای برآورده‌نشدهٔ صفر» حتی برای پلن حل‌کننده هم تحت تقاضای تصادفی دست‌یافتنی نبود — این نتیجه دست‌کاری نشده و صادقانه گزارش شده است. جزئیات: `docs/limitations.md`.

## ساختار مخزن

```text
src/disruption_lab/   هسته: مدل‌ها، پارسر، کالیبراسیون، سناریو، پلنر،
                      شبیه‌سازی، پارتو، گیت، بازطراحی، بازخورد،
                      پایپ‌لاین، بنچمارک، CLI و اپ اختیاری Streamlit
tests/                تست‌های واحد و یکپارچه (شامل رگرسیون Plan A/Plan B)
examples/             شبکهٔ نمونه و پیام‌های فارسی/انگلیسی
data/                 دیتاست مصنوعی ۱۲۰ پیام فارسی/انگلیسی + مولد آن
docs/                 معماری، روش، پروتکل بنچمارک، محدودیت‌ها، نقشهٔ راه
results/              خروجی‌های تولیدشدهٔ بنچمارک (تنها منبع اعداد README)
.github/workflows/    CI شامل ruff و pytest
```

## راه‌اندازی اختیاری مدل زنده

هسته به‌صورت کامل آفلاین کار می‌کند. تنظیمات مدل زنده فقط از متغیرهای محیطی (`.env.example`) خوانده می‌شوند و کلید واقعی نباید کامیت شود. در این مخزن هیچ تست زندهٔ LLM/Jev ادعا نشده است، چون هیچ کلیدی ارائه یا فراخوانی‌ای ثبت نشده است.

## یادداشت

این اسکلت با کمک هوش مصنوعی و بر اساس مشخصات مکتوب ساخته شده است؛ پیش از ارائه، همهٔ ماژول‌ها را مرور و برای توضیح آماده کن. نقشهٔ راه مطالعه: `docs/study-roadmap-fa.md`.
