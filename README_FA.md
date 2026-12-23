<div align="center">

# آزمایشگاه تصمیم‌گیری اختلال — نسخهٔ ۲

**سامانهٔ تصمیم‌یار دوزبانه، تصادفی و کنترل‌شده با گیت ریسک برای بازیابی زنجیرهٔ لجستیک**

[English](README.md) · [معماری و نحوهٔ کار](#نحوهٔ-کار) · [نتایج کلیدی](#نتایج-کلیدی) · [مدل ریاضی](#مدل-ریاضی-و-اعتبارسنجی) · [شروع سریع](#شروع-سریع) · [ساختار مخزن](#ساختار-مخزن)

</div>

<p align="center">
  <a href="https://github.com/Parham24x/disruption-decision-lab-v2/actions/workflows/ci.yml"><img src="https://github.com/Parham24x/disruption-decision-lab-v2/actions/workflows/ci.yml/badge.svg" alt="CI" /></a>
  <img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.11+" />
  <img src="https://img.shields.io/badge/License-MIT-2EA043?style=flat-square" alt="MIT License" />
  <img src="https://img.shields.io/badge/OR--Tools-%3E%3D9.8-4285F4?style=flat-square&logo=google&logoColor=white" alt="OR-Tools" />
  <img src="https://img.shields.io/badge/PuLP-%3E%3D2.8%2C%3C3-5A67D8?style=flat-square" alt="PuLP" />
  <img src="https://img.shields.io/badge/SimPy-%3E%3D4.0-0D9488?style=flat-square" alt="SimPy" />
  <br />
  <img src="https://img.shields.io/badge/Pydantic-%3E%3D2.5-E92063?style=flat-square&logo=pydantic&logoColor=white" alt="Pydantic" />
  <img src="https://img.shields.io/badge/NumPy-%3E%3D1.26-013243?style=flat-square&logo=numpy&logoColor=white" alt="NumPy" />
  <img src="https://img.shields.io/badge/Pandas-%3E%3D2.0-150458?style=flat-square&logo=pandas&logoColor=white" alt="Pandas" />
  <img src="https://img.shields.io/badge/Matplotlib-%3E%3D3.8-11557C?style=flat-square" alt="Matplotlib" />
  <img src="https://img.shields.io/badge/Streamlit-UI-FF4B4B?style=flat-square&logo=streamlit&logoColor=white" alt="Streamlit" />
  <img src="https://img.shields.io/badge/pytest-%3E%3D8.0-0A9EDC?style=flat-square&logo=pytest&logoColor=white" alt="pytest" />
  <img src="https://img.shields.io/badge/Ruff-%3E%3D0.4-D7FF64?style=flat-square&logo=ruff&logoColor=black" alt="Ruff" />
</p>


![Workflow](docs/assets/workflow.svg)

## صورت مسئله

پیام‌های عملیاتی بدون ساختار (فارسی یا انگلیسی) مانند مسدود شدن مسیر، پنچر شدن خودرو، سیل، جهش تقاضا یا تأخیر تأمین‌کننده باید به‌سرعت به پلن بازیابی تبدیل شوند. اجرای کورکورانهٔ روش‌های اکتشافی یا بهینه‌سازی قطعی می‌تواند به تأخیرهای دمی سنگین، تقاضای برآورده‌نشده و خطاهای پارسر منجر شود.

## فرضیه

ترکیب یک پارسر احتمالی دوزبانه (آگاه از نفی/رفع اختلال و استخراج یال و خودرو) با شبیه‌سازی رویدادگسستهٔ تصادفی همبسته، حل‌کنندهٔ آگاه از زمان و ظرفیت، محاسبهٔ دقیق `CVaR95`، قید شانس و **گیت کنترل‌ریسک قطعی** باعث **خودکارسازی انتخابی و قابل‌ممیزی** و حذف اجرای خودکار ناامن در شرایط ابهام می‌شود.

## نحوهٔ کار

1. **پیام اپراتور (`FA` / `EN`)** — دریافت گزارش متنی بدون ساختار فارسی یا انگلیسی همراه با فایل توپولوژی شبکهٔ لجستیک (`nodes`, `edges`, `capacities`, `vehicles`).
2. **پارسر احتمالی** — تطبیق واژگان تخصصی دوزبانه، تشخیص نفی و رفع اختلال، تفکیک جمله‌واره برای هشدارهای چنداختلاله (compound) و استخراج صریح شناسهٔ یال و خودرو (شامل اعداد ترتیبی) پشت پروتکل قابل تعویض `MessageParser`. مقیاس‌دهی دمایی (`T = 0.75`) جداگانه در دستور `calibrate` برازش و گزارش می‌شود (داخل `parse_message()` اعمال نمی‌شود).
3. **مولد سناریو** — نمونه‌گیری همبسته از عدم قطعیت با عامل مشترک (`z ~ N(0, 1)`)، اعداد تصادفی مشترک (CRN)، تفکیک کامل بذرهای تصمیم و ارزیابی، تأخیر/عدم دسترسی خودروی پشتیبان و اختلال ثانویه.
4. **برنامه‌ریز شبه-VRPTW** — تولید قالب‌های بازیابی آگاه از جهش تقاضا (تغییر مسیر، پشتیبان، تعویق) با حذف خودروی خراب و بهینه‌سازی آگاه از زمان و ظرفیت با زنجیرهٔ پشتیبان **`OR-Tools` → `PuLP` → `Greedy`**.
5. **شبیه‌سازی SimPy** — ارزیابی گسسته-رویداد شامل مسیر برگشت، ظرفیت هر سفر، فراخوانی خودروی پشتیبان، اختلال ثانویه و محاسبهٔ دقیق **`CVaR95`** روی بدترین `ceil(0.05n)` خروجی.
6. **جبههٔ پارتو ۵-هدفه + گیت ریسک قطعی** — استخراج جبههٔ غیرمغلوب (`هزینه`، `تأخیر`، `CVaR95`، `سطح سرویس`، `کمبود`)، اعمال قیود بودجه و شانس (`P(SL < 0.95) <= 0.10`)، اولویت‌دهی به طرح‌های بدون خودروی خراب و ارجاع اجباری موارد `unknown`، چنداختلاله (compound) یا گره نامشخص مشخصاً به `HUMAN_REVIEW` (نه `AUTO_APPROVE`) با خروجی `AUTO_APPROVE` / `HUMAN_REVIEW` / `BLOCK`.
7. **حلقهٔ بازبرنامه‌ریزی و بازخورد** — پایش وضعیت در مسیر، ثبت تأیید/رد/تغییر انسانی در CLI یا رابط Streamlit، نگهداری ردپای JSONL و به‌روزرسانی پیشین مدت اختلال.

## نتایج کلیدی

همهٔ اعداد زیر مستقیماً از `results/benchmark.json` بازتولیدشده پس از اصلاح معیارها و بیس‌لاین‌ها استخراج شده‌اند (**۱۲۰ اپیزود** در ۳ بذر اصلی `[123, 124, 125]`، **۱۵۰ تکرار تصمیم و ۱۵۰ تکرار ارزیابی** روی بذرهای مجزا، حل‌کنندهٔ فعال `ortools` و بیس‌لاین مستقل از پارسر `heuristic_only`، بدون استفاده از مدل زندهٔ LLM/Jev).

| بازو (Arm) | میانگین هزینه | فاصله اطمینان ۹۵٪ | سطح سرویس | CVaR95 تأخیر (ساعت) | پشیمانی (Regret) | ناامن\|خودکار | ناامن کل (/N) | ارجاع (ریسک مدل‌نشده) |
|---|---:|---|---:|---:|---:|---:|---:|---:|
| `heuristic_only` | 702.2 | [651.5, 756.4] | 0.933 | 2.50 | 193.2 | 1.000 (120/120) | 1.000 | 0.000 |
| `parser_heuristic` | 1162.1 | [981.8, 1343.2] | 0.994 | 5.91 | 653.1 | 0.358 (43/120) | 0.358 | 0.000 |
| `deterministic_opt_only` | 540.8 | [488.9, 598.1] | 0.995 | 2.59 | 31.8 | 0.150 (18/120) | 0.150 | 0.000 |
| `parser_sim_no_gate` | 574.9 | [526.9, 628.7] | 0.987 | 2.20 | 65.9 | 0.275 (33/120) | 0.275 | 0.000 |
| `parser_opt_sim_no_gate` | 504.5 | [453.4, 561.1] | 0.993 | 2.17 | -4.5 | 0.167 (20/120) | 0.167 | 0.000 |
| **`full_system_gate`** | **506.2** | **[455.7, 562.1]** | **0.992** | **2.15** | **-2.8** | **0.012 (1/86)** | **0.008** | **0.283** |
| `oracle_upper_bound` | 509.0 | [458.8, 563.2] | 0.992 | 2.06 | 0.0 | 0.133 (16/120) | 0.133 | 0.000 |

- **تعریف معیارها**: ستون «ناامن|خودکار» نرخ **شرطی** نقض سیاست روی اپیزودهای تأییدخودکار (`unsafe_auto / n_auto_approved`) را نشان می‌دهد و از نرخ کل (`unsafe_auto / N`) و نرخ ارجاع به انسان (**ریسک تصمیم انسانی و تأخیر مدل‌نشده**) تفکیک شده است (در حساسیت خطای انسانی فرضی ۰٪ / ۵٪ / ۱۰٪ روی ۳۴ اپیزود ارجاع‌شده، نرخ ناامنی کل سیستم به‌ترتیب `0.008` / `0.022` / `0.037` است). نقض سیاست روی نمونه‌های held-out عبارت است از: `tail_risk > 0.25` یا `service < 0.80` یا `P(SL < 0.95) > 0.10` یا `CVaR95 > 5.0h`.
- **آستانهٔ پیش‌فرض و دامنهٔ اعتبار**: مقدار `max_service_shortfall_prob = 0.10` یک **پیش‌فرض طراحی پروژه (نه ازپیش‌ثبت‌شده)** و یکسان‌سازی‌شده در تمام کد و رابط کاربری است (نسخهٔ اولیه `0.05` سخت‌گیرانه بود و v2 به‌صورت موقت به `0.50` تغییر کرد؛ فراخواننده همچنان می‌تواند `0.05` را صریحاً ارسال کند). مقدار تحویل علاوه بر ضریب ایمنی اپسیلون، ضریب `DEMAND_SURGE` را نیز لحاظ می‌کند. تمام داده‌ها **مصنوعی** هستند و هیچ LLM واقعی ارزیابی نشده است (پروتکل قابل تعویض `MessageParser` امکان اتصال آداپتور LLM را بدون تغییر کد پایین‌دست فراهم می‌کند). در این بنچمارک، گیت کامل ۷۱٫۷٪ (86/120) را خودکار تأیید و ۲۸٫۳٪ (34/120) را ارجاع می‌دهد.
- **پارسر (دادهٔ نگه‌داشته‌شدهٔ قالبی، `n = 24`)**: فارسی `0.833`، انگلیسی `0.833`، کل `0.833` (Brier `0.327`، خطای مدت `1.000h`).
- **پارسر (دادهٔ خارج از قالب مصنوعی OOD، `n = 40`)**: فارسی `0.800`، انگلیسی `0.950`، کل `0.875` (Brier `0.210`، خطای مدت `0.469h`).
- **کالیبراسیون (بدون نشت درون‌نمونه‌ای)**: مقیاس‌دهی دمایی روی `validation` (`n = 24`، `T = 0.75`) برازش شده و روی `test` مستقل (`n = 24`) ارزیابی شده است.
- **نمودارهای بازتولیدشده**: [`results/benchmark_cost_service.png`](results/benchmark_cost_service.png) · [`results/benchmark_risk_coverage.png`](results/benchmark_risk_coverage.png) · [`results/benchmark_risk_escalation.png`](results/benchmark_risk_escalation.png) · [`results/pareto_front.png`](results/pareto_front.png) · [`results/pareto_sensitivity.png`](results/pareto_sensitivity.png) · [`results/parser_calibration.png`](results/parser_calibration.png).

<details>
<summary><strong>نتایج چندشبکه‌ای و اختلال همزمان (<code>results/benchmark_networks.csv</code>)</strong></summary>

<br>

| حالت | فروشگاه | خودرو | یال مسدود اضافه | پلن‌ها | نتیجهٔ گیت | پلن منتخب | هزینه | سرویس | CVaR95 (ساعت) | احتمال کمبود |
|---|---:|---:|---:|---:|---|---|---:|---:|---:|---:|
| `small` | 3 | 2 | 0 | 14 | `auto_approve` | `reroute_B_V2` | 494.18 | 0.988 | 1.604 | 0.080 |
| `medium` | 6 | 4 | 0 | 18 | `auto_approve` | `reroute_B_V4` | 982.18 | 0.995 | 1.559 | 0.000 |
| `large` | 10 | 6 | 0 | 22 | `auto_approve` | `reroute_S2_V4` | 1197.99 | 0.995 | 0.539 | 0.013 |
| `small_simultaneous_2edges` | 3 | 2 | 1 | 14 | `auto_approve` | `reroute_B_V2` | 689.76 | 0.988 | 4.093 | 0.080 |
| `medium_simultaneous_2edges` | 6 | 4 | 2 | 18 | `auto_approve` | `backup_B` | 1292.15 | 0.982 | 1.490 | 0.093 |
توجه: ستون‌های هزینه/سرویس/CVaR95/کمبود مربوط به طرحِ بهترین‌امتیاز هستند (فیلدهای `best_*` در `benchmark_networks.csv`)؛ ستون «پلن منتخب» انتخاب گیت است و این دو می‌توانند متفاوت باشند.

</details>

## مدل ریاضی و اعتبارسنجی

جزئیات کامل مجموعه‌ها، متغیرهای تصمیم، تابع هدف، قیود، توجیه اقتصادی وزن‌ها و تست‌های اعتبارسنجی شبیه‌سازی در [`docs/math_model_and_validation.md`](docs/math_model_and_validation.md) آمده است.

تابع امتیاز تساوی‌شکن پس از اعمال قیود (هرگز گیت ریسک را دور نمی‌زند):

```math
\mathrm{score}(p) = \mathbb{E}[\mathrm{cost}(p)] + 25 \cdot \mathrm{CVaR}_{0.95}(\mathrm{delay}(p)) + 200 \cdot P(\mathrm{delay}(p) > 5\text{h})
```

قید شانس پیش‌فرض: `P(service_level < 0.95) <= 0.10` (پیش‌فرض طراحی پروژه، نه ازپیش‌ثبت‌شده؛ مقادیر سخت‌گیرانه مانند `0.05` به‌صورت صریح در `RiskBudget` قابل تنظیم‌اند). مقدار برنامه‌ریزی‌شده علاوه بر ضریب ایمنی مشتق از اپسیلون، جهش تقاضا (`DEMAND_SURGE`) را نیز لحاظ می‌کند. در صورت `unknown` بودن نوع اختلال، نامشخص بودن گره آسیب‌دیده یا تشخیص پیام چنداختلاله (compound)، تصمیم به‌صورت اجباری به `human_review` ارجاع داده می‌شود.

## شروع سریع

```bash
python -m pip install -e ".[dev,solver]"

# اجرای دمو برای پیام فارسی و انگلیسی
python -m disruption_lab.cli demo --message-file examples/message_fa.txt --network examples/network.json --reps 500 --seed 42
python -m disruption_lab.cli demo --message-file examples/message_en.txt --network examples/network.json --reps 500 --seed 42

# ارزیابی پارسر، کالیبراسیون و اجرای بنچمارک
python -m disruption_lab.cli parser-eval
python -m disruption_lab.cli calibrate
python -m disruption_lab.cli benchmark --scenarios 120 --reps 150 --seed 123
python -m disruption_lab.cli sensitivity --reps 500 --seed 42

# تست‌ها و بررسی سبک کد
python -m pytest -q
python -m ruff check src tests
python -m ruff format --check src tests
```

<details>
<summary><strong>ورودی/خروجی نمونه و رابط کاربری Streamlit</strong></summary>

<br>

**ورودی (`examples/message_en.txt`):**
> The route to store B is blocked for about six hours due to heavy traffic and the disruption is severe.

**خروجی (`examples/expected_demo_output.json`، ۵۰۰ تکرار، بذر ۴۲):**
- سیگنال: `route_blockage`، فروشگاه `B`، مدت `6.0h`، شدت `0.85`، اطمینان `0.644`.
- پلن‌های ارزیابی‌شده: `14` (قالب‌های شبکهٔ کامل + `solver_ortools`).
- جبههٔ پارتو: `reroute_B_V1`، `reroute_B_V2`، `backup_B`.
- نتیجهٔ گیت: `auto_approve` با پلن منتخب `reroute_B_V2` (هزینهٔ میانگین `521.1`، امتیاز `569.9`، `CVaR95 = 1.93h`، احتمال کمبود `0.082`).

**رابط تعاملی اختیاری:**
```bash
python -m pip install -e ".[ui]"
streamlit run src/disruption_lab/streamlit_app.py
```
پشتیبانی از بارگذاری فایل JSON شبکهٔ دلخواه، اسلایدر بودجهٔ ریسک، جدول مقایسهٔ پلن‌ها، نمودار جبههٔ پارتو و دکمه‌های تأیید/رد/تغییر (Override) که در JSONL ثبت شده و پیشین مدت اختلال را به‌روزرسانی می‌کنند.

</details>

## ساختار مخزن

```text
src/disruption_lab/   هستهٔ پایپ‌لاین: مدل‌ها، پارسر، کالیبراسیون، سناریو، برنامه‌ریز،
                      شبیه‌سازی، پارتو، گیت، بازبرنامه‌ریزی، بازخورد، بنچمارک، CLI و UI
tests/                تست‌های واحد، یکپارچه‌سازی و رگرسیون
examples/             network.json، پیام‌های FA/EN و expected_demo_output.json
data/                 دادهٔ قالبی ۱۲۰ سطری + مجموعهٔ OOD مصنوعی ۴۰ سطری
docs/                 معماری، مدل ریاضی، روش‌شناسی، پروتکل بنچمارک، محدودیت‌ها و assets/
results/              خروجی‌های بازتولیدشدهٔ CSV/JSON/MD و نمودارها
.github/workflows/    CI (نصب .[dev,solver] و اجرای ruff + pytest)
```

مستندات تکمیلی: [`docs/architecture.md`](docs/architecture.md) · [`docs/benchmark-protocol.md`](docs/benchmark-protocol.md) · [`docs/methods.md`](docs/methods.md) · [`docs/limitations.md`](docs/limitations.md) · [`docs/study-roadmap-fa.md`](docs/study-roadmap-fa.md) · [`data/README.md`](data/README.md).

## محدودیت‌ها

داده‌ها مصنوعی هستند و صحت‌سنجی صنعتی انجام نشده است. مجموعهٔ OOD به‌صورت دستی/مصنوعی مستقل از قالب‌های مولد ساخته شده و جایگزین لاگ واقعی اپراتورها نیست. پارسر مبتنی بر قاعده محدودیت پوشش واژگانی دارد و وزن‌های خطی اسکالاریزاسیون پیش‌فرض‌های مرجع قابل‌تنظیم از طریق `SelectionWeights` هستند.
