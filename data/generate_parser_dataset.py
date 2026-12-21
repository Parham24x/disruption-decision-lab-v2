"""Deterministic generator for the synthetic parser dataset.

Run: python data/generate_parser_dataset.py
Writes data/parser_messages_fa_en.csv (60 Persian + 60 English rows).
The data is synthetic template text, not real operational messages.
"""

import csv
import re
from pathlib import Path

OUT = Path(__file__).with_name("parser_messages_fa_en.csv")

FA_NODES = {"A": "فروشگاه الف", "B": "فروشگاه ب", "C": "فروشگاه ج", "": ""}
EN_NODES = {"A": "store A", "B": "store B", "C": "store C", "": "the store"}
FA_DURS = [
    ("شش ساعت", 6.0), ("۳ ساعت", 3.0), ("۹۰ دقیقه", 1.5), ("دو روز", 48.0),
    ("دوازده ساعت", 12.0), ("۴۵ دقیقه", 0.75), ("چهار ساعت", 4.0), ("", None),
]
EN_DURS = [
    ("six hours", 6.0), ("3 hours", 3.0), ("90 minutes", 1.5), ("two days", 48.0),
    ("twelve hours", 12.0), ("45 minutes", 0.75), ("four hours", 4.0), ("", None),
]
FA_SEVS = [("شدید", 0.85), ("متوسط", 0.5), ("زیاد", 0.7), ("کم", 0.25), ("", 0.45)]
EN_SEVS = [("severe", 0.85), ("moderate", 0.5), ("high", 0.7), ("low", 0.25), ("", 0.45)]

FA_TEMPLATES = {
    "route_blockage": [
        "مسیر {node} به دلیل ترافیک سنگین حدود {dur} مسدود است و وضعیت {sev} گزارش شده است.",
        "جاده منتهی به {node} {dur} بسته است و شرایط {sev} است.",
        "حرکت به سمت {node} به علت انسداد مسیر برای {dur} متوقف شده است؛ وضعیت {sev}.",
        "ترافیک سنگین در مسیر {node} باعث مسدودی حدود {dur} شده است.",
        "از مسدود بودن راه {node} برای حدود {dur} گزارش رسیده است؛ شدت اختلال {sev}.",
    ],
    "vehicle_breakdown": [
        "{veh} در مسیر {node} خراب شده است و تعمیر آن حدود {dur} طول می‌کشد؛ وضعیت {sev} است.",
        "ماشین توزیع {node} خراب شده و برای {dur} زمین‌گیر است.",
        "کامیون حامل بار {node} از کار افتاده است؛ خرابی {sev} است و تعمیر {dur} طول می‌کشد.",
        "خودرو حمل بار در مسیر {node} دچار خرابی شده و حدود {dur} متوقف است.",
        "گزارش خرابی خودرو در مسیر {node} آمده است؛ مدت توقف حدود {dur} و شدت {sev}.",
    ],
    "demand_surge": [
        "تقاضا در {node} به صورت {sev} افزایش یافته است و سفارش‌ها برای {dur} زیاد شده‌اند.",
        "هجوم مشتریان به {node} باعث افزایش تقاضا شده و این وضعیت {dur} ادامه دارد.",
        "در {node} افزایش تقاضا دیده می‌شود؛ شرایط {sev} است و حدود {dur} ادامه دارد.",
        "سفارش‌های {node} ناگهان زیاد شده‌اند و تقاضا برای {dur} در سطح {sev} است.",
        "افزایش سفارش در {node} گزارش شده است و بار کاری برای {dur} بالا رفته است.",
    ],
    "supplier_delay": [
        "تامین کننده محموله {node} را با تاخیر ارسال می‌کند و تحویل حدود {dur} عقب افتاده است؛ وضعیت {sev} است.",
        "محموله تامین کننده برای {node} دیر رسیده و تامین برای {dur} به تعویق افتاده است.",
        "تاخیر تامین کننده باعث شده موجودی {node} برای {dur} در خطر باشد؛ شدت {sev}.",
        "ارسال محموله از تامین کننده به {node} حدود {dur} تاخیر دارد.",
        "گزارش تاخیر تامین کننده برای {node} رسیده است؛ مدت تاخیر حدود {dur}.",
    ],
    "none": [
        "در مسیر {node} هیچ مشکلی نیست و همه چیز عادی است.",
        "ارسال‌ها به {node} طبق برنامه انجام می‌شود و اختلالی نیست.",
        "وضعیت {node} عادی است و مشکلی گزارش نشده است.",
        "بدون اختلال، تحویل بار به {node} طبق برنامه پیش می‌رود.",
        "همه چیز در مسیر {node} طبیعی است و مسئله‌ای وجود ندارد.",
    ],
    "unknown": [
        "مشکلی در عملیات پیش آمده است اما جزئیات آن مشخص نیست.",
        "گزارشی از یک اختلال منتشر شده و علت آن معلوم نیست.",
        "ایستایی در ارسال‌ها رخ داده است و اطلاعات کافی در دست نیست.",
        "یک مشکل نامشخص در زنجیره تحویل {node} گزارش شده است.",
        "وضعیت مبهم است و هنوز نوع اختلال مشخص نشده است.",
    ],
}

EN_TEMPLATES = {
    "route_blockage": [
        "The route to {node} is blocked for about {dur} due to heavy traffic and the disruption is {sev}.",
        "The road to {node} has been closed for {dur}; conditions are {sev}.",
        "Movement toward {node} is stopped for {dur} because the route is blocked; severity is {sev}.",
        "Heavy traffic on the way to {node} has caused a blockage of about {dur}.",
        "Reports say the road to {node} is blocked for about {dur}; disruption severity is {sev}.",
    ],
    "vehicle_breakdown": [
        "The delivery truck on the way to {node} broke down and repair will take about {dur}; the situation is {sev}.",
        "The distribution vehicle for {node} has broken down and is stopped for {dur}.",
        "The truck carrying goods to {node} failed; breakdown is {sev} and repair takes {dur}.",
        "A vehicle carrying freight to {node} suffered a breakdown and is stopped for about {dur}.",
        "A vehicle breakdown on the route to {node} was reported; downtime is about {dur} and severity is {sev}.",
    ],
    "demand_surge": [
        "Demand at {node} has increased in a {sev} way and orders are high for about {dur}.",
        "A surge of customers at {node} has increased demand and this will last for {dur}.",
        "A demand surge is happening at {node}; conditions are {sev} for about {dur}.",
        "Orders for {node} suddenly surged and demand stays {sev} for about {dur}.",
        "Increased orders at {node} were reported and workload is high for about {dur}.",
    ],
    "supplier_delay": [
        "The supplier shipment to {node} is delayed and delivery is about {dur} late; the situation is {sev}.",
        "The supplier delivery for {node} arrived late and supply is delayed by about {dur}.",
        "A supplier delay puts stock at {node} at risk for about {dur}; severity is {sev}.",
        "The supplier shipment to {node} is delayed by about {dur}.",
        "A supplier delay for {node} was reported; delay duration is about {dur}.",
    ],
    "none": [
        "There is no problem on the route to {node} and everything is operating normally.",
        "Deliveries to {node} are on schedule and there is no disruption.",
        "The situation at {node} is normal and no problem has been reported.",
        "Without any disruption, freight delivery to {node} proceeds as planned.",
        "Everything on the route to {node} is fine and there is no issue.",
    ],
    "unknown": [
        "A problem has occurred in operations but the details are not clear.",
        "A disruption was reported and its cause is unknown.",
        "Deliveries have stalled and there is not enough information available.",
        "An unclear problem in the delivery chain of {node} was reported.",
        "The situation is ambiguous and the type of disruption is not yet known.",
    ],
}

TYPES = [
    "route_blockage", "vehicle_breakdown", "demand_surge",
    "supplier_delay", "none", "unknown",
]


def _clean(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    text = text.replace(" .", ".").replace(" ؟", "؟")
    return text


def _split_for(global_index: int) -> str:
    mod = global_index % 5
    if mod == 3:
        return "validation"
    if mod == 4:
        return "test"
    return "train"


def build_rows() -> list[dict]:
    rows: list[dict] = []
    idx = 0
    configs = [
        ("fa", FA_TEMPLATES, FA_NODES, [("A",), ("B",), ("C",)], FA_DURS, FA_SEVS, "خودرو"),
        ("en", EN_TEMPLATES, EN_NODES, [("A",), ("B",), ("C",)], EN_DURS, EN_SEVS, "vehicle"),
    ]
    for lang, templates, node_forms, _unused, durs, sevs, veh in configs:
        for dtype in TYPES:
            for v in range(10):
                template = templates[dtype][v % 5]
                if dtype == "none":
                    node_id, dur_hours, sev_val = ["A", "B", "C"][v % 3], 0.0, 0.0
                    node_text = node_forms[node_id]
                    dur_text, sev_text = "", ""
                elif dtype == "unknown":
                    node_id = ["A", "B", "C", ""][v % 4]
                    node_text = node_forms.get(node_id, "")
                    dur_text, dur_hours = durs[v % len(durs)]
                    sev_text, sev_val = sevs[v % len(sevs)]
                    if dur_hours is None:
                        dur_hours = ""
                else:
                    node_id = ["A", "B", "C"][v % 3] if v != 6 and v != 7 else ""
                    if v == 7:  # ambiguous variant
                        template = templates[dtype][0]
                    node_text = node_forms.get(node_id, "")
                    dur_text, dur_hours = durs[v % 7] if v != 5 else ("", None)
                    sev_text, sev_val = sevs[v % len(sevs)]
                    if dur_hours is None:
                        dur_hours = ""
                if v == 7 and dtype not in {"none", "unknown"}:
                    # Ambiguous wording: drop type-specific keywords.
                    if lang == "fa":
                        text = f"مشکلی در مسیر {node_text} پیش آمده و ارسال‌ها متوقف‌اند و شرایط نامشخص است."
                    else:
                        text = f"A problem occurred on the way to {node_text} and deliveries are stopped; details are unclear."
                    dur_hours = ""
                else:
                    text = template.format(
                        node=node_text, dur=dur_text, sev=sev_text, veh=veh
                    )
                rows.append(
                    {
                        "id": f"{lang}_{idx + 1:03d}",
                        "language": lang,
                        "text": _clean(text),
                        "true_type": dtype,
                        "true_node": node_id,
                        "true_duration_hours": dur_hours,
                        "true_severity": sev_val,
                        "split": _split_for(idx),
                    }
                )
                idx += 1
    return rows


def main() -> None:
    rows = build_rows()
    assert len(rows) == 120, len(rows)
    with OUT.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(
            fh,
            fieldnames=[
                "id", "language", "text", "true_type", "true_node",
                "true_duration_hours", "true_severity", "split",
            ],
        )
        writer.writeheader()
        writer.writerows(rows)
    print(f"wrote {len(rows)} rows to {OUT.name}")


if __name__ == "__main__":
    main()
