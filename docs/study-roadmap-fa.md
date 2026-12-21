# نقشهٔ راه مطالعه (برای دانشجو)

این پروژه یک نمونهٔ پژوهشی (PoC) است؛ هدفش یادگیری و قابل‌دفاع‌کردن ایده است، نه ادعای صنعتی‌بودن.

## ترتیب مطالعهٔ کد

1. `src/disruption_lab/models.py` — قرارداد داده‌ها و اعتبارسنجی‌ها را بفهم.
2. `examples/` — شبکه و دو پیام فارسی/انگلیسی را اجرا کن:
   `python -m disruption_lab.cli demo --message-file examples/message_fa.txt --network examples/network.json --reps 500 --seed 42`
3. `parser.py` — ببین عدم‌قطعیت چطور به احتمال تبدیل می‌شود و در `scenarios.py` اثر می‌گذارد.
4. `planner.py` — پلن‌های پارامتری (wait/reroute/backup/split/combined) و نقش solver را مرور کن.
5. `simulation.py` — هزینه دقیقاً از چه اجزایی ساخته می‌شود و delay دوبار شمرده نمی‌شود.
6. `pareto.py` و `gate.py` — تست رگرسیون Plan A/Plan B را در `tests/test_pareto_gate.py` اجرا و توضیح بده.
7. `benchmark.py` و `results/benchmark.md` — هفت arm، معیارها و تحلیل حساسیت را بخوان.

## تمرین‌های پیشنهادی

- پارسر را با پیام‌های واقعیِ ساختگی خودت تست کن و خطاهایش را پیدا کن.
- آستانهٔ ریسک (tail risk) را تغییر بده و اثرش روی escalation را در نتایج ببین.
- یک edge را در `network.json` مسدود کن و ببین پلنر چه می‌کند.
- `python -m disruption_lab.cli parser-eval` و `calibrate` را اجرا و ECE/Brier را تفسیر کن.
- محدودیت‌های `docs/limitations.md` را حفظ کن و در ارائه، ادعای بیش از حد نکن.

## قبل از ارائه

- `python -m ruff check src tests` و `python -m pytest -q` باید پاس شوند.
- اعداد README فقط از فایل‌های `results/` خوانده می‌شوند؛ عددی دستی وارد نکن.
- اگر کلید مدل زنده نداری، صریح بگو «هیچ LLM/Jev زنده‌ای تست نشده است».
