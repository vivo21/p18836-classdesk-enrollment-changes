#!/usr/bin/env python
"""Rebuild the seven browser screenshots and their DOM assertions.

Run from a checkout of solution-ref (or another branch that contains the
reference enrollment services):

    .\.venv\Scripts\python.exe scripts\capture_evidence.py

Required environment variable: CLASS_DESK_DB_PASSWORD.
Optional: CLASS_DESK_DB_NAME (default classdesk_evidence), CLASS_DESK_DB_HOST,
CLASS_DESK_DB_PORT, CLASS_DESK_DB_USER, CLASS_DESK_EDGE_PATH.
The script resets only the selected synthetic demonstration database.
"""
import hashlib
import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.request
from datetime import timedelta
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
SHOTS = ROOT / "evidence" / "screenshots"
EDGE = os.environ.get(
    "CLASS_DESK_EDGE_PATH",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
)


def fail(message, code=2):
    print(message, file=sys.stderr)
    raise SystemExit(code)


def database_name():
    value = os.environ.get("CLASS_DESK_DB_NAME") or "classdesk_evidence"
    if not re.fullmatch(r"[A-Za-z0-9_]+", value):
        fail("CLASS_DESK_DB_NAME must contain only letters, digits and underscores")
    return value


def ensure_database(name):
    import psycopg
    from psycopg import sql

    password = os.environ.get("CLASS_DESK_DB_PASSWORD")
    if not password:
        fail("请设置 CLASS_DESK_DB_PASSWORD（本机 PostgreSQL 密码）")
    host = os.environ.get("CLASS_DESK_DB_HOST", "127.0.0.1")
    port = os.environ.get("CLASS_DESK_DB_PORT", "5433")
    user = os.environ.get("CLASS_DESK_DB_USER", "postgres")
    with psycopg.connect(
        host=host, port=port, user=user, password=password, dbname="postgres", autocommit=True
    ) as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1 FROM pg_database WHERE datname = %s", [name])
            if cursor.fetchone() is None:
                cursor.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def wait_for_server(base_url, seconds=30):
    deadline = time.time() + seconds
    last_error = None
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(base_url + "/", timeout=2) as response:
                if response.status == 200:
                    return
        except Exception as exc:  # pragma: no cover - startup race
            last_error = exc
        time.sleep(0.25)
    fail(f"server did not become ready: {last_error}")


def main():
    if not os.environ.get("CLASS_DESK_DB_PASSWORD"):
        fail("请设置 CLASS_DESK_DB_PASSWORD（本机 PostgreSQL 密码）")
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        fail("Playwright 未安装：请先执行 .venv/Scripts/python.exe -m pip install -r requirements-evidence.txt")
    if not (ROOT / "enrollments" / "services.py").exists():
        fail("请在 solution-ref 分支的工作树中运行该脚本（需要 enrollments/services.py）")

    name = database_name()
    ensure_database(name)
    env = os.environ.copy()
    env["CLASS_DESK_DB_NAME"] = name
    env["PYTHONUTF8"] = "1"
    env["DJANGO_ALLOW_ASYNC_UNSAFE"] = "true"

    def manage(*args):
        result = subprocess.run(
            [sys.executable, str(ROOT / "manage.py"), *args],
            cwd=str(ROOT),
            env=env,
            text=True,
            capture_output=True,
        )
        if result.returncode != 0:
            fail(f"manage.py {' '.join(args)} failed:\n{result.stdout}\n{result.stderr}")
        return result.stdout

    manage("migrate", "--noinput")
    anchor_text = "2026-12-28T22:00:00+08:00"
    manage("seed_demo", "--reset", "--anchor", anchor_text)

    os.environ["CLASS_DESK_DB_NAME"] = name
    os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings"
    os.environ["DJANGO_ALLOW_ASYNC_UNSAFE"] = "true"
    sys.path.insert(0, str(ROOT))
    import django

    django.setup()
    from django.utils import timezone
    from django.utils.dateparse import parse_datetime

    from enrollments import services
    from enrollments.models import Course, Enrollment, LedgerEntry, Member

    anchor = parse_datetime(anchor_text)
    if timezone.is_naive(anchor):
        anchor = timezone.make_aware(anchor, timezone.get_current_timezone())
    course = Course.objects.get(code="QM-103")
    waiting_one = Member.objects.get(name="沈予安")
    waiting_two = Member.objects.get(name="周知夏")
    leaving = Member.objects.get(name="林澈")
    first, _ = services.create_enrollment(waiting_one.pk, course.pk)
    second, _ = services.create_enrollment(waiting_two.pk, course.pk)
    confirmed = Enrollment.objects.get(member=leaving, course=course, status="confirmed")
    cancelled, refund, promoted = services.cancel_enrollment(confirmed.pk)
    wait_one_time = anchor + timedelta(days=2, hours=8)
    wait_two_time = wait_one_time + timedelta(minutes=1)
    cancel_time = anchor + timedelta(days=2, hours=9)
    Enrollment.objects.filter(pk=first.pk).update(created_at=wait_one_time)
    Enrollment.objects.filter(pk=second.pk).update(created_at=wait_two_time)
    Enrollment.objects.filter(pk=confirmed.pk).update(cancelled_at=cancel_time)
    LedgerEntry.objects.filter(enrollment=confirmed, kind="refund").update(
        created_at=cancel_time
    )
    print(
        f"scenario waiting_one={first.pk} waiting_two={second.pk} "
        f"cancelled={confirmed.pk} refund={refund} promoted={promoted}"
    )

    course2 = Course.objects.get(code="QM-102")
    course3 = Course.objects.get(code="QM-103")
    course4 = Course.objects.get(code="QM-104")
    member1 = Member.objects.get(name="林澈")
    member3 = Member.objects.get(name="周知夏")
    member4 = Member.objects.get(name="许望舒")
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    server = subprocess.Popen(
        [sys.executable, str(ROOT / "manage.py"), "runserver", f"127.0.0.1:{port}", "--noreload"],
        cwd=str(ROOT),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    results = []
    try:
        wait_for_server(base)
        SHOTS.mkdir(parents=True, exist_ok=True)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                executable_path=EDGE if Path(EDGE).exists() else None,
                headless=True,
                args=["--disable-gpu"],
            )
            page = browser.new_page(viewport={"width": 1440, "height": 1000})

            def body_text():
                return page.locator("body").inner_text()

            def geometry(selector):
                locator = page.locator(selector).first
                if locator.count() == 0:
                    return None
                box = locator.bounding_box()
                return {key: round(value, 2) for key, value in box.items()} if box else None

            def record(filename, caption, role, labels, extra_geometry=None, db_checks=None):
                page.evaluate("window.scrollTo(0, 0)")
                page.wait_for_timeout(150)
                text = body_text()
                found = {label: (label in text) for label in labels}
                assert all(found.values()), f"{filename}: missing labels {found}"
                latin = re.findall(r"[A-Za-z]+", text)
                assert not latin, f"{filename}: visible Latin letters {latin[:20]}"
                path = SHOTS / filename
                page.screenshot(path=str(path), full_page=False)
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
                item = {
                    "file": filename,
                    "caption": caption,
                    "role": role,
                    "url": page.url,
                    "viewport": f"{page.viewport_size['width']}x{page.viewport_size['height']}",
                    "scroll_y": page.evaluate("window.scrollY"),
                    "sha256": digest,
                    "labels": found,
                    "latin_letters_in_visible_text": [],
                    "geometry": extra_geometry or {},
                    "dom_assertions_ok": True,
                }
                if db_checks is not None:
                    item["db_checks"] = db_checks
                results.append(item)

            page.goto(base + "/", wait_until="load")
            record(
                page,
                "01-home.png",
                "参考解课程总览：六门课程、已确认/候补/待确认/剩余人数；基础摄影构图已满并显示候补与待确认人数。",
                "运营/学员公开总览",
                ["课程总览", "已确认", "候补", "待确认", "基础摄影构图", "课程已满"],
                {"course_rows": page.locator("table tbody tr").count()},
            )

            page.set_viewport_size({"width": 1440, "height": 1700})
            page.goto(f"{base}/courses/{course2.pk}/", wait_until="load")
            record(
                page,
                "02-early-bird-coupon-course.png",
                "参考解课程详情（陶艺拉坯两周班）：显示票价、早鸟价、早鸟截止、选择学员、优惠码输入框与立即报名。",
                "运营/学员报名页",
                ["早鸟价", "优惠码", "选择学员", "立即报名", "陶艺拉坯两周班"],
                {"coupon_input": geometry("#coupon_code"), "submit_button": geometry("form[action$='/enroll/'] button")},
            )

            page.goto(f"{base}/courses/{course3.pk}/", wait_until="load")
            record(
                page,
                "03-waitlist-offer-course.png",
                "参考解课程详情（基础摄影构图，容量 4 已满）：报名按钮为加入候补；候补队列显示沈予安待确认、周知夏候补中及确认名额/放弃名额/取消候补按钮。",
                "运营处理候补邀约页",
                ["加入候补", "候补队列", "沈予安", "周知夏", "待确认", "确认名额", "放弃名额", "候补中", "取消候补"],
                {
                    "queue_heading": geometry("h3"),
                    "accept_button": geometry("form[action$='/offer/accept/'] button"),
                    "decline_button": geometry("form[action$='/offer/decline/'] button"),
                },
            )

            page.set_viewport_size({"width": 1440, "height": 1000})
            page.goto(f"{base}/members/{member1.pk}/", wait_until="load")
            record(
                page,
                "04-member-refund-ledger.png",
                "参考解学员详情（林澈）：基础摄影构图已取消，账单明细显示报名收费 198.00 元与退款 158.40 元。",
                "学员账单与退款页",
                ["已取消", "报名收费", "退款", "158.40", "基础摄影构图"],
                {"refund_message": geometry(".messages li")},
            )

            page.set_viewport_size({"width": 1440, "height": 1700})
            page.goto(f"{base}/courses/{course2.pk}/", wait_until="load")
            page.select_option("select#member_id", label="林澈")
            page.fill("#coupon_code", "WELCOME15")
            page.locator("form[action$='/enroll/'] button[type=submit]").click()
            page.wait_for_load_state("load")
            enrollment = Enrollment.objects.get(member=member1, course=course2, status="confirmed")
            charge = LedgerEntry.objects.get(enrollment=enrollment, kind="charge")
            assert enrollment.price_cents == 20800 and charge.amount_cents == 20800
            record(
                page,
                "05-enroll-success.png",
                "提交报名后的成功反馈：选择学员林澈、填写 WELCOME15，课程详情页显示报名成功、已收取 208.00 元，并新增林澈的已确认记录。",
                "运营/学员报名成功后",
                ["报名成功", "已收取 ¥208.00", "林澈", "已确认", "陶艺拉坯两周班"],
                {"feedback": geometry(".messages li")},
                {"enrollment_id": enrollment.pk, "price_cents": enrollment.price_cents, "charge_cents": charge.amount_cents},
            )

            page.goto(f"{base}/courses/{course4.pk}/", wait_until="load")
            page.select_option("select#member_id", label="周知夏")
            page.fill("#coupon_code", "NOT-A-CODE")
            page.locator("form[action$='/enroll/'] button[type=submit]").click()
            page.wait_for_load_state("load")
            assert not Enrollment.objects.filter(member=member3, course=course4).exists()
            record(
                page,
                "06-enroll-error-invalid-coupon.png",
                "提交无效优惠码后的失败反馈：选择学员周知夏、填写 NOT-A-CODE，课程详情页显示报名未完成与优惠码不可用，未新增报名。",
                "运营/学员报名失败状态",
                ["报名未完成", "优惠码不可用", "周知夏", "手工皮具小包", "优惠码"],
                {"feedback": geometry(".messages li")},
                {"enrollment_created": False},
            )

            page.set_viewport_size({"width": 1440, "height": 1000})
            page.goto(f"{base}/members/{member4.pk}/", wait_until="load")
            before_confirmed = Enrollment.objects.filter(member=member4, status="confirmed").count()
            page.locator("form[action$='/cancel/'] button").first.click()
            page.wait_for_load_state("load")
            after_confirmed = Enrollment.objects.filter(member=member4, status="confirmed").count()
            cancelled_enrollment = (
                Enrollment.objects.filter(member=member4, status="cancelled")
                .order_by("-cancelled_at")
                .first()
            )
            refund_entry = LedgerEntry.objects.filter(
                enrollment=cancelled_enrollment, kind="refund"
            ).first()
            assert cancelled_enrollment is not None and refund_entry is not None
            assert after_confirmed == before_confirmed - 1
            record(
                page,
                "07-cancel-success-refund.png",
                "从学员详情页提交取消后的成功反馈：显示报名已取消、账单已同步，课程状态为已取消，并新增退款账单。",
                "运营/学员取消成功后",
                ["报名已取消", "账单已同步", "已取消", "退款", "报名收费"],
                {"feedback": geometry(".messages li")},
                {
                    "before_confirmed": before_confirmed,
                    "after_confirmed": after_confirmed,
                    "cancelled_enrollment_id": cancelled_enrollment.pk,
                    "refund_cents": refund_entry.amount_cents,
                },
            )
            browser.close()
    finally:
        server.terminate()
        try:
            server.wait(timeout=10)
        except subprocess.TimeoutExpired:
            server.kill()

    manifest = {
        "generated_at": timezone.now().isoformat(),
        "branch": "solution-ref",
        "base_url": f"http://127.0.0.1:<ephemeral>",
        "browser": "Microsoft Edge via Playwright (see requirements-evidence.txt)",
        "data": (
            f"{name}, seed_demo --reset --anchor {anchor_text}; QM-103 waitlist timestamps "
            "fixed to 2026-12-31 06:00/06:01 and cancellation to 2026-12-31 07:00. "
            "Action feedback screenshots capture the actual run timestamp of the browser action."
        ),
        "assertions_file": "assertions.json",
        "dom_assertions_ok": True,
        "visible_latin_letters_absent": True,
        "screenshots": results,
    }
    (SHOTS / "assertions.json").write_text(
        json.dumps(
            {
                item["file"]: {
                    "url": item["url"].replace(base, "http://127.0.0.1:<ephemeral>"),
                    "viewport": item["viewport"],
                    "scroll_y": item["scroll_y"],
                    "labels": item["labels"],
                    "geometry": item["geometry"],
                    "db_checks": item.get("db_checks", {}),
                    "dom_assertions_ok": item["dom_assertions_ok"],
                    "latin_letters_in_visible_text": item["latin_letters_in_visible_text"],
                }
                for item in results
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    (SHOTS / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"captured {len(results)} screenshots into {SHOTS}")
    for item in results:
        print(item["file"], item["viewport"], item["sha256"], item["dom_assertions_ok"])


if __name__ == "__main__":
    main()
