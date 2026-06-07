import os
import sys
import json
import uuid
import csv
import datetime
import threading
from io import StringIO
from flask import Flask, request, jsonify, send_file, send_from_directory, abort
from urllib.parse import urlparse

# Import the core crawler logic
from crawler_core import EnhancedWebCrawler, ddg_find_urls

app = Flask(__name__, static_folder=os.path.join(os.path.dirname(os.path.abspath(__file__)), "ui"), template_folder=os.path.join(os.path.dirname(os.path.abspath(__file__)), "ui")

# In‑memory task store (for demo; replace with SQLite for production)
TASKS = {}

def _create_task(url, keyword_str, mode):
    task_id = str(uuid.uuid4())
    keywords = [k.strip() for k in keyword_str.split(",")] if keyword_str else ["gowithguide"]
    task = {
        "id": task_id,
        "url": url,
        "keywords": keywords,
        "mode": mode,
        "status": "queued",
        "logs": [],
        "results": [],
        "search": {"results": [], "error": None, "warning": False},
        "created_at": datetime.datetime.utcnow().isoformat() + "Z",
        "finished_at": None,
        "crawler": None,
        "thread": None,
    }
    TASKS[task_id] = task
    return task

def _log(task, message):
    timestamp = datetime.datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
    task["logs"].append(f"{timestamp} - {message}")

def _run_crawler(task):
    _log(task, "Starting crawler …")
    task["status"] = "running"
    def status_cb(msg):
        _log(task, msg)
    def progress_cb(value):
        pass
    def result_cb(res):
        task["results"].append(res)

    crawler = EnhancedWebCrawler(
        start_url=task["url"],
        crawl_mode=task["mode"],
        keywords=task["keywords"],
        status_callback=status_cb,
        progress_callback=progress_cb,
        result_callback=result_cb,
    )
    task["crawler"] = crawler
    try:
        crawler.start_crawling()
        _log(task, f"Crawler finished – {len(task['results'])} matches found.")
    except Exception as e:
        _log(task, f"Crawler error: {e}")
    _run_search(task)
    task["status"] = "completed"
    task["finished_at"] = datetime.datetime.utcnow().isoformat() + "Z"

def _run_search(task):
    _log(task, "Starting DuckDuckGo search …")
    try:
        domain = urlparse(task["url"] if task["url"].startswith(("http://", "https://")) else f"https://{task['url']}" ).netloc
    except Exception:
        domain = ""
    if not domain:
        task["search"]["error"] = "Could not determine domain from URL."
        _log(task, task["search"]["error"])
        return
    query = f"site:{domain} \"{task['keywords'][0] if task['keywords'] else ''}\""
    results, method, error = ddg_find_urls(query, domain=domain, keywords=task["keywords"], max_results=20)
    if error == "NO_KEYWORD_DOMAIN_MATCH":
        task["search"]["warning"] = True
        task["search"]["error"] = error
        _log(task, "DDG returned results but none matched keywords/domain.")
    elif error:
        task["search"]["error"] = error
        _log(task, f"DDG error: {error}")
    else:
        task["search"]["results"] = results
        _log(task, f"DDG search completed – {len(results)} matches.")

@app.route('/')
def index():
    return send_from_directory(app.static_folder, "index.html")

# ---------- API ----------
@app.route('/api/start', methods=['POST'])
def api_start():
    data = request.get_json(force=True)
    url = data.get('url')
    keywords = data.get('keywords', "")
    mode = data.get('mode', 'Standard')
    if not url:
        return jsonify({"error": "Missing 'url' parameter"}), 400
    task = _create_task(url, keywords, mode)
    t = threading.Thread(target=_run_crawler, args=(task,), daemon=True)
    task["thread"] = t
    t.start()
    return jsonify({"task_id": task["id"]})

@app.route('/api/stop/<task_id>', methods=['POST'])
def api_stop(task_id):
    task = TASKS.get(task_id)
    if not task:
        return jsonify({"error": "Task not found"}), 404
    crawler = task.get('crawler')
    if crawler:
        crawler.user_stopped = True
        _log(task, "User requested stop.")
    return jsonify({"status": "stopping"})

@app.route('/api/poll/<task_id>', methods=['GET'])
def api_poll(task_id):
    task = TASKS.get(task_id)
    if not task:
        return jsonify({"error": "Task not found"}), 404
    resp = {
        "status": task["status"],
        "logs": task["logs"][-20:],
        "results": task["results"],
        "search": task["search"],
        "progress": None,
    }
    return jsonify(resp)

@app.route('/api/history', methods=['GET'])
def api_history():
    hist = []
    for t in TASKS.values():
        hist.append({
            "id": t["id"],
            "url": t["url"],
            "mode": t["mode"],
            "status": t["status"],
            "created_at": t["created_at"],
            "finished_at": t.get("finished_at"),
            "result_count": len(t["results"]),
        })
    return jsonify(hist)

@app.route('/api/save_crawl/<task_id>', methods=['GET'])
def api_save_crawl(task_id):
    task = TASKS.get(task_id)
    if not task or not task["results"]:
        return abort(404)
    csv_io = StringIO()
    writer = csv.DictWriter(csv_io, fieldnames=["source_url", "matched_url", "keyword", "location_type", "element", "attribute", "content", "timestamp"])
    writer.writeheader()
    for r in task["results"]:
        writer.writerow(r)
    csv_io.seek(0)
    return send_file(csv_io, mimetype="text/csv", as_attachment=True, download_name=f"crawl_{task_id}.csv")

@app.route('/api/save_search/<task_id>', methods=['GET'])
def api_save_search(task_id):
    task = TASKS.get(task_id)
    if not task or not task["search"]["results"]:
        return abort(404)
    csv_io = StringIO()
    writer = csv.DictWriter(csv_io, fieldnames=["title", "url", "snippet"])
    writer.writeheader()
    for r in task["search"]["results"]:
        writer.writerow(r)
    csv_io.seek(0)
    return send_file(csv_io, mimetype="text/csv", as_attachment=True, download_name=f"search_{task_id}.csv")

if __name__ == '__main__':
    # Use "flask run" or a production WSGI server on PythonAnywhere
    app.run(host='0.0.0.0', port=5000, debug=False)
import threading
import json
import os
import sys

# Optimization: Disable WebKitGTK hardware acceleration on Linux to prevent system hangs/freezes.
# This is a common issue with WebKitGTK on certain drivers (NVIDIA/Intel).
if sys.platform.startswith('linux'):
    os.environ['WEBKIT_DISABLE_COMPOSITING_MODE'] = '1'
    os.environ['WEBKIT_FORCE_SANDBOX'] = '0'

from crawler_core import EnhancedWebCrawler, ddg_find_urls
from urllib.parse import urlparse
import csv
import datetime
from io import StringIO

class Api:
    def __init__(self):
        self.window = None
        self.crawler = None
        self.crawling_thread = None
        self.search_thread = None

    def set_window(self, window):
        self.window = window

    def update_status(self, message):
        if self.window:
            escaped_message = json.dumps(message)
            self.window.evaluate_js(f"window.updateStatus({escaped_message})")

    def update_progress(self, value):
        if self.window:
            self.window.evaluate_js(f"window.updateProgress({value})")

    def add_crawl_result(self, result):
        if self.window:
            self.window.evaluate_js(f"window.addCrawlResult({json.dumps(result)})")

    def finish_crawl(self, total_matches):
        if self.window:
            self.window.evaluate_js(f"window.finishCrawl({total_matches})")

    def finish_search(self, results, error, is_warning):
        if self.window:
            self.window.evaluate_js(f"window.finishSearch({json.dumps(results)}, {json.dumps(error)}, {'true' if is_warning else 'false'})")

    def start_crawl(self, url, keyword, mode):
        self.stop_crawl()

        if keyword == "Custom":
            keywords = ["gowithguide"] # Should ideally come from UI
        else:
            keywords = [k.strip() for k in keyword.split(",")]

        # Start Crawler
        self.crawler = EnhancedWebCrawler(
            start_url=url,
            crawl_mode=mode,
            keywords=keywords,
            status_callback=self.update_status,
            progress_callback=self.update_progress,
            result_callback=self.add_crawl_result # Real-time result reporting
        )

        def crawler_task():
            results = []
            try:
                results = self.crawler.start_crawling()
            except Exception as e:
                self.update_status(f"Error: {str(e)}")
            
            # Results are already sent in real-time via result_callback in EnhancedWebCrawler.
            self.finish_crawl(len(results))
            self.crawler_results_cache = results

        self.crawling_thread = threading.Thread(target=crawler_task, daemon=True)
        self.crawling_thread.start()

        # Start Web Search automatically!
        def search_task():
            domain = ""
            try:
                parsed = urlparse(url if url.startswith(("http://", "https://")) else "https://" + url)
                domain = parsed.netloc
            except:
                pass
            
            if not domain:
                self.finish_search([], "Could not determine domain from URL.", False)
                return

            query = f'site:{domain} "{keywords[0] if keywords else ""}"'
            
            try:
                # Tell UI search is starting
                if self.window:
                    self.window.evaluate_js("window.startSearchUI()")
                
                results, method, error = ddg_find_urls(query, domain=domain, keywords=keywords, max_results=20)
                
                is_warning = False
                if error == 'NO_KEYWORD_DOMAIN_MATCH':
                    is_warning = True
                    # The user wants NO raw results shown when this warning happens.
                    results = []
                
                self.finish_search(results, error if error != 'NO_KEYWORD_DOMAIN_MATCH' else '', is_warning)
                self.search_results_cache = results

            except Exception as e:
                self.finish_search([], str(e), False)

        self.search_thread = threading.Thread(target=search_task, daemon=True)
        self.search_thread.start()

    def stop_crawl(self):
        if self.crawler:
            self.crawler.user_stopped = True
            self.crawler.queue.clear()
            
    def save_crawl_results(self):
        if not hasattr(self, 'crawler_results_cache') or not self.crawler_results_cache:
            return False
        
        file_types = ('CSV files (*.csv)', 'All files (*.*)')
        if self.window:
            result = self.window.create_file_dialog(
                webview.SAVE_DIALOG, 
                directory='', 
                save_filename=f"crawl_report_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.csv", 
                file_types=file_types
            )
            if result and isinstance(result, tuple) and len(result) > 0:
                file_path = result[0]
                csv_file = StringIO()
                writer = csv.DictWriter(csv_file, fieldnames=['source_url', 'matched_url', 'keyword', 'location_type', 'element', 'attribute', 'content_sample', 'timestamp'])
                writer.writeheader()
                for r in self.crawler_results_cache:
                    writer.writerow({
                        'source_url': r['source_url'],
                        'matched_url': r['matched_url'],
                        'keyword': r['keyword'],
                        'location_type': r['location_type'],
                        'element': r['element'],
                        'attribute': r['attribute'],
                        'content_sample': r['content'][:300] if r['content'] else '',
                        'timestamp': r['timestamp']
                    })
                with open(file_path, 'w', newline='', encoding='utf-8') as f:
                    f.write(csv_file.getvalue())
                return True
        return False

    def save_search_results(self):
        if not hasattr(self, 'search_results_cache') or not self.search_results_cache:
            return False
            
        file_types = ('CSV files (*.csv)', 'All files (*.*)')
        if self.window:
            result = self.window.create_file_dialog(
                webview.SAVE_DIALOG, 
                directory='', 
                save_filename=f"websearch_results_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.csv", 
                file_types=file_types
            )
            if result and isinstance(result, tuple) and len(result) > 0:
                file_path = result[0]
                with open(file_path, 'w', newline='', encoding='utf-8') as f:
                    writer = csv.DictWriter(f, fieldnames=['title', 'url', 'snippet'])
                    writer.writeheader()
                    for item in self.search_results_cache:
                        writer.writerow({
                            'title': item.get('title', ''),
                            'url': item.get('url', ''),
                            'snippet': item.get('snippet', '')
                        })
                return True
        return False

def main():
    api = Api()
    ui_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'ui')
    index_html = os.path.join(ui_dir, 'index.html')
    
    # Check if we are running in dev mode or installed
    if not os.path.exists(index_html):
        print(f"Error: Could not find UI files at {ui_dir}")
        sys.exit(1)

    window = webview.create_window(
        'Enhanced Web Crawler',
        url=f'file://{index_html}',
        js_api=api,
        width=1000,
        height=800
    )
    api.set_window(window)
    webview.start(debug=False)

if __name__ == '__main__':
    main()
