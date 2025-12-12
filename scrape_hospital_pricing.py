# scrape_hospital_pricing.py
import csv
import os
import time
import json
from playwright.sync_api import sync_playwright

HOSPITALS_CSV = "hospitals.csv"
RESULTS_CSV = "results.csv"
DOWNLOAD_DIR = "downloaded_files"

os.makedirs(DOWNLOAD_DIR, exist_ok=True)


def intercept_search_api(page, hospital_name):
    """
    Captures the backend API response that contains
    correct hospital search results and file URLs.
    """

    result = {"files": [], "found": False}

    def handle_response(response):
        url = response.url.lower()

        # Identify API endpoint used by the website
        if "hospitalpricingfiles" in url and ("search" in url or "hospital" in url):
            try:
                data = response.json()

                # Data is a list of hospital entries
                for item in data:
                    if hospital_name.lower() in item.get("name", "").lower():
                        result["found"] = True
                        result["files"] = item.get("files", [])
            except:
                pass

    page.on("response", handle_response)
    return result


def main():
    hospitals = []
    with open(HOSPITALS_CSV, newline="", encoding="utf-8") as f:
        rd = csv.DictReader(f)
        for row in rd:
            hospitals.append({
                "name": (row.get("name") or "").strip(),
                "state": (row.get("state") or "").strip()
            })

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
            name = h["name"]
            state = h["state"]

            print(f"\n=== Processing: {name} ({state}) ===")

            page.goto("https://hospitalpricingfiles.org/")
            page.wait_for_load_state("load")

            # API interceptor
            api_data = intercept_search_api(page, name)

            # Fill search UI
            page.fill("input#search", name)
            page.select_option("select[name='states']", state)

            # Click search (JS fallback)
            page.eval_on_selector("button.search-button2", "el => el.click()")

            # Wait for network to complete
            time.sleep(2)

            if not api_data["found"]:
                print("  No matching result returned by API.")
                writer.writerow([name, state, "no_results", ""])
                rf.flush()
                continue

            files = api_data["files"]
            if not files:
                print("  No Price Transparency Files in API result.")
                writer.writerow([name, state, "no_files", ""])
                rf.flush()
                continue

            # API contains real download URLs
            file_url = files[0].get("url") or files[0].get("download_url")

            if not file_url:
                print("  API did not return a file URL.")
                writer.writerow([name, state, "no_file_url", ""])
                rf.flush()
                continue

            # Download file using Playwright
            with context.expect_download() as dl_info:
                page.evaluate(f"window.open('{file_url}', '_self');")

            dl = dl_info.value
            filename = dl.suggested_filename or (name + ".csv")
            save_path = os.path.join(DOWNLOAD_DIR, filename)
            dl.save_as(save_path)

            print("  SUCCESS:", save_path)
            writer.writerow([name, state, "success", save_path])
            rf.flush()

        browser.close()
        rf.close()


if __name__ == "__main__":
    main()
