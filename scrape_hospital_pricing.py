# scrape_hospital_pricing.py
import csv
import os
import time
from playwright.sync_api import sync_playwright, TimeoutError

HOSPITALS_CSV = "hospitals.csv"    # input CSV; header: name,state
RESULTS_CSV = "results.csv"
DOWNLOAD_DIR = "downloaded_files"

os.makedirs(DOWNLOAD_DIR, exist_ok=True)


def click_state_on_map(page, state_code):
    """Click a state on the SVG map; fallback to first state."""
    page.wait_for_selector("svg.us-state-map .state", timeout=15000)
    sel = f'svg.us-state-map .state[data-name="{state_code}"]'
    loc = page.locator(sel)
    if loc.count() > 0:
        loc.first.click()
        return True
    # fallback
    page.locator("svg.us-state-map .state").first.click()
    return True


def stable_select_option(page, selector, value, retries=8, delay=0.3):
    """Try selecting dropdown option several times."""
    for _ in range(retries):
        try:
            page.locator(selector).select_option(value)
            return True
        except:
            time.sleep(delay)
    return False


def reliable_click_submit(page):
    """Very reliable submit click."""
    selector = "button.search-button2"
    btn = page.locator(selector)

    try:
        btn.click()
        return
    except:
        pass

    try:
        btn.click(force=True)
        return
    except:
        pass

    page.eval_on_selector(selector, "el => el.click()")


def remove_default_results(page):
    """Remove the default Alabama (or other state) results list."""
    page.evaluate("""
        const el = document.querySelector('section.section-state-results');
        if (el) el.remove();
    """)


def capture_search_result_link(page, timeout_s=3):
    """
    Capture the real search results inside `section.section-search-results`.
    This avoids fallback lists replacing the flashed results.
    """

    # Ensure search results container is present
    try:
        page.wait_for_selector("section.section-search-results", timeout=8000)
    except TimeoutError:
        return None

    start = time.time()

    while time.time() - start < timeout_s:

        # Only search inside correct container
        container = page.locator("section.section-search-results")

        locator = container.locator("text=Price Transparency File").locator(
            "xpath=ancestor::div[1]//a"
        )

        if locator.count() > 0:
            return locator.last

        time.sleep(0.03)

    return None


def main():
    # Load hospitals
    hospitals = []
    with open(HOSPITALS_CSV, newline="", encoding="utf-8") as f:
        rd = csv.DictReader(f)
        for row in rd:
            hospitals.append({
                "name": (row.get("name") or row.get("hospital") or "").strip(),
                "state": (row.get("state") or "").strip().upper()
            })

    # Prepare results file
    new_file = not os.path.exists(RESULTS_CSV)
    rf = open(RESULTS_CSV, "a", newline="", encoding="utf-8")
    writer = csv.writer(rf)
    if new_file:
        writer.writerow(["hospital", "state", "status", "file_path"])

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=False)
        context = browser.new_context(accept_downloads=True)
        page = context.new_page()

        for h in hospitals:
            hospital_name = h["name"]
            state_code = h["state"]
            print(f"\n=== Processing: {hospital_name} — {state_code} ===")

            try:
                # Step 1: load page
                page.goto("https://hospitalpricingfiles.org/")
                page.wait_for_load_state("networkidle")

                # Step 2: click state on map
                if not click_state_on_map(page, state_code):
                    writer.writerow([hospital_name, state_code, "failed_map_click", ""])
                    rf.flush()
                    continue

                # Step 3: wait for input
                try:
                    page.wait_for_selector("input#search", timeout=15000)
                except TimeoutError:
                    writer.writerow([hospital_name, state_code, "no_search_ui", ""])
                    rf.flush()
                    continue

                # page.fill("input#search", "")
                page.fill("input#search", hospital_name)

                # Step 4: select state dropdown
                if not stable_select_option(page, "select[name='states']", state_code):
                    writer.writerow([hospital_name, state_code, "dropdown_failed", ""])
                    rf.flush()
                    continue

                # Step 5: click submit
                reliable_click_submit(page)

                # Step 6: remove old fallback result list
                remove_default_results(page)

                # Step 7: capture fresh results
                link = capture_search_result_link(page, timeout_s=0.8)

                if not link:
                    print("  No fresh search results captured.")
                    writer.writerow([hospital_name, state_code, "no_results", ""])
                    rf.flush()
                    continue

                # Step 8: download file
                try:
                    with page.expect_download() as dl_info:
                        link.click()

                    dl = dl_info.value
                    suggested = dl.suggested_filename or f"{hospital_name}.dat"
                    save_path = os.path.join(DOWNLOAD_DIR, suggested)
                    dl.save_as(save_path)

                    print(f"  SUCCESS: Downloaded -> {save_path}")
                    writer.writerow([hospital_name, state_code, "success", save_path])
                    rf.flush()

                except Exception as e:
                    print(f"  ERROR during download: {e}")
                    writer.writerow([hospital_name, state_code, "download_failed", ""])
                    rf.flush()
                    continue

            except Exception as e:
                print(f"  FATAL ERROR: {e}")
                writer.writerow([hospital_name, state_code, "fatal_error", ""])
                rf.flush()
                continue

        browser.close()
        rf.close()


if __name__ == "__main__":
    main()
