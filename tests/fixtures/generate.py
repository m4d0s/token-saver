#!/usr/bin/env python3
"""Генератор эталонных логов для проверки качества сокращения.

Каждый эталон: <имя>.log (вывод команды) и <имя>.expect (строки, которые обязаны
остаться в сокращённом выводе дословно, по одной на строку). Логи детерминированы.
Запуск: python3 tests/fixtures/generate.py
"""

from pathlib import Path

HERE = Path(__file__).resolve().parent
SP = "/home/dev/proj/.venv/lib/python3.12/site-packages"


def write(name, lines, expect):
    (HERE / f"{name}.log").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (HERE / f"{name}.expect").write_text("\n".join(expect) + "\n", encoding="utf-8")


def pytest_log():
    L = ["============================= test session starts ==============================",
         "platform linux -- Python 3.12.3, pytest-8.2.0, pluggy-1.5.0",
         "rootdir: /home/dev/proj", "collected 640 items", ""]
    for m in range(32):
        L.append(f"tests/test_module_{m:02d}.py " + "." * 20 + f" [{(m + 1) * 3:3d}%]")
    for i in range(400):
        L.append(f"tests/test_api.py::test_endpoint_{i} PASSED")
    L += ["", "=================================== FAILURES ===================================",
          "___________________________ test_create_order_total ____________________________", "",
          "Traceback (most recent call last):",
          '  File "/home/dev/proj/tests/test_orders.py", line 88, in test_create_order_total',
          "    resp = client.post('/orders', json=payload)"]
    for k in range(6):
        L += [f'  File "{SP}/requests/sessions.py", line {500 + k * 37}, in request',
              "    resp = self.send(prep, **send_kwargs)"]
    for k in range(5):
        L += [f'  File "{SP}/_pytest/python.py", line {150 + k * 11}, in pytest_pyfunc_call',
              "    result = testfunction(**testargs)"]
    L += ['  File "/home/dev/proj/app/orders/service.py", line 214, in compute_total',
          "    return sum(item.price * item.qty for item in items) + order.shipping",
          "TypeError: unsupported operand type(s) for +: 'int' and 'NoneType'", ""]
    for i in range(120):
        L.append(f"  /home/dev/proj/.venv/lib/python3.12/site-packages/pydantic/_internal/_config.py:{i}: "
                 f"PydanticDeprecatedSince20 notice {i}")
    L += ["=========================== short test summary info ============================",
          "FAILED tests/test_orders.py::test_create_order_total - TypeError: unsupported operand",
          "============ 1 failed, 639 passed, 120 warnings in 41.27s ============"]
    write("pytest", L, [
        '  File "/home/dev/proj/tests/test_orders.py", line 88, in test_create_order_total',
        '  File "/home/dev/proj/app/orders/service.py", line 214, in compute_total',
        "    return sum(item.price * item.qty for item in items) + order.shipping",
        "TypeError: unsupported operand type(s) for +: 'int' and 'NoneType'",
        "FAILED tests/test_orders.py::test_create_order_total - TypeError: unsupported operand",
        "============ 1 failed, 639 passed, 120 warnings in 41.27s ============",
    ])


def jest_log():
    L = ["> shop-web@1.4.0 test", "> jest --ci", ""]
    for i in range(300):
        L.append(f" PASS  src/components/Widget{i}.test.tsx ({0.2 + i % 7 / 10:.1f} s)")
    L += [" FAIL  src/cart/cart.test.ts", "  ● Cart › applies discount", "",
          "    TypeError: Cannot read properties of undefined (reading 'rate')", "",
          "      at applyDiscount (src/cart/discount.ts:31:22)",
          "      at Object.<anonymous> (src/cart/cart.test.ts:57:5)"]
    for k in range(9):
        L.append(f"      at Promise.then.completed (node_modules/jest-circus/build/utils.js:{298 + k}:28)")
    L.append("      at processTicksAndRejections (node:internal/process/task_queues:95:5)")
    L += ["", "Test Suites: 1 failed, 300 passed, 301 total",
          "Tests:       1 failed, 1850 passed, 1851 total", "Time:        63.402 s",
          "npm ERR! Test failed.  See above for more details."]
    write("jest", L, [
        " FAIL  src/cart/cart.test.ts",
        "    TypeError: Cannot read properties of undefined (reading 'rate')",
        "      at applyDiscount (src/cart/discount.ts:31:22)",
        "      at Object.<anonymous> (src/cart/cart.test.ts:57:5)",
        "Tests:       1 failed, 1850 passed, 1851 total",
        "npm ERR! Test failed.  See above for more details.",
    ])


def maven_log():
    L = ["[INFO] Scanning for projects...", "[INFO] Building shop-service 2.3.1"]
    for i in range(350):
        L.append(f"[INFO] Downloaded from central: https://repo.maven.apache.org/maven2/org/lib{i}/lib{i}-1.{i}.jar (12 kB at 300 kB/s)")
    L += ["[INFO] Running com.acme.shop.OrderServiceTest",
          "[ERROR] Tests run: 12, Failures: 0, Errors: 1, Skipped: 0, Time elapsed: 2.1 s <<< FAILURE!",
          "[ERROR] createOrder(com.acme.shop.OrderServiceTest)  Time elapsed: 0.4 s  <<< ERROR!",
          "java.lang.IllegalStateException: Inventory not reserved for sku=AB-17",
          "\tat com.acme.shop.inventory.Reservations.require(Reservations.java:44)",
          "\tat com.acme.shop.OrderService.create(OrderService.java:120)"]
    for k in range(14):
        L.append(f"\tat org.springframework.aop.framework.ReflectiveMethodInvocation.proceed(ReflectiveMethodInvocation.java:{180 + k})")
    for k in range(8):
        L.append(f"\tat java.base/jdk.internal.reflect.DirectMethodHandleAccessor.invoke(DirectMethodHandleAccessor.java:{100 + k})")
    L += ["\tat com.acme.shop.OrderServiceTest.createOrder(OrderServiceTest.java:58)",
          "\tat org.junit.platform.engine.support.hierarchical.NodeTestTask.execute(NodeTestTask.java:151)",
          "", "[INFO] Results:", "[ERROR] Errors: ",
          "[ERROR]   OrderServiceTest.createOrder:58 IllegalState Inventory not reserved for sku=AB-17",
          "[ERROR] Tests run: 240, Failures: 0, Errors: 1, Skipped: 3",
          "[INFO] BUILD FAILURE"]
    write("maven", L, [
        "java.lang.IllegalStateException: Inventory not reserved for sku=AB-17",
        "\tat com.acme.shop.inventory.Reservations.require(Reservations.java:44)",
        "\tat com.acme.shop.OrderService.create(OrderService.java:120)",
        "\tat com.acme.shop.OrderServiceTest.createOrder(OrderServiceTest.java:58)",
        "[ERROR]   OrderServiceTest.createOrder:58 IllegalState Inventory not reserved for sku=AB-17",
        "[ERROR] Tests run: 240, Failures: 0, Errors: 1, Skipped: 3",
        "[INFO] BUILD FAILURE",
    ])


def pip_log():
    L = []
    for i in range(400):
        L += [f"Collecting pkg{i}==1.{i}.0", f"  Downloading pkg{i}-1.{i}.0-py3-none-any.whl ({i % 90 + 10} kB)"]
    L += ["ERROR: Could not find a version that satisfies the requirement odoo-addon-sale-x==17.0.1.2 (from versions: none)",
          "ERROR: No matching distribution found for odoo-addon-sale-x==17.0.1.2"]
    write("pip", L, L[-2:])


def cargo_log():
    L = []
    for i in range(380):
        L.append(f"   Compiling crate-{i} v0.{i % 9}.{i}")
    L += ["error[E0308]: mismatched types", "  --> src/billing/invoice.rs:77:18", "   |",
          "77 |     let total: u64 = amount * rate;", "   |                ---   ^^^^^^^^^^^^^ expected `u64`, found `f64`",
          "", "error: could not compile `billing` (lib) due to 1 previous error"]
    write("cargo", L, ["error[E0308]: mismatched types", "  --> src/billing/invoice.rs:77:18",
                       "error: could not compile `billing` (lib) due to 1 previous error"])


def applog():
    L = []
    for i in range(900):
        lvl = "DEBUG" if i % 3 else "INFO"
        L.append(f"2026-12-05 10:{i // 60:02d}:{i % 60:02d},123 {lvl} odoo.modules.loading: loading module m{i} ({i}/900)")
    L.insert(612, "2026-12-05 10:10:12,123 ERROR odoo.sql_db: bad query: UPDATE sale_order SET state='done' WHERE id=17")
    L.insert(613, "psycopg2.errors.SerializationFailure: could not serialize access due to concurrent update")
    write("odoo_app", L, L[612:614] + [L[-1]])


if __name__ == "__main__":
    for fn in (pytest_log, jest_log, maven_log, pip_log, cargo_log, applog):
        fn()
