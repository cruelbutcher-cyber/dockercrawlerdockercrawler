// Polyfill for standard browser compatibility when pywebview is not present
if (typeof pywebview === 'undefined') {
    window.pywebview = {
        api: {
            start_crawl: function(url, keyword, mode) {
                fetch('/api/start', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ url: url, keyword: keyword, mode: mode })
                });
            },
            stop_crawl: function() {
                fetch('/api/stop', { method: 'POST' });
            },
            save_crawl_results: function() {
                return fetch('/api/save_crawl')
                    .then(response => response.blob())
                    .then(blob => {
                        const url = window.URL.createObjectURL(blob);
                        const a = document.createElement('a');
                        a.style.display = 'none';
                        a.href = url;
                        a.download = `crawl_report_${new Date().toISOString().replace(/T/, '_').replace(/\..+/, '').replace(/:/g, '')}.csv`;
                        document.body.appendChild(a);
                        a.click();
                        window.URL.revokeObjectURL(url);
                        return true;
                    })
                    .catch(err => {
                        console.error(err);
                        return false;
                    });
            },
            save_search_results: function() {
                return fetch('/api/save_search')
                    .then(response => response.blob())
                    .then(blob => {
                        const url = window.URL.createObjectURL(blob);
                        const a = document.createElement('a');
                        a.style.display = 'none';
                        a.href = url;
                        a.download = `websearch_results_${new Date().toISOString().replace(/T/, '_').replace(/\..+/, '').replace(/:/g, '')}.csv`;
                        document.body.appendChild(a);
                        a.click();
                        window.URL.revokeObjectURL(url);
                        return true;
                    })
                    .catch(err => {
                        console.error(err);
                        return false;
                    });
            }
        }
    };

    // Connect to Server-Sent Events for real-time updates
    const eventSource = new EventSource('/api/events');
    eventSource.onmessage = function(event) {
        const data = JSON.parse(event.data);
        if (data.type === 'status') {
            window.updateStatus(data.message);
        } else if (data.type === 'progress') {
            window.updateProgress(data.value);
        } else if (data.type === 'result') {
            window.addCrawlResult(data.result);
        } else if (data.type === 'finish_crawl') {
            window.finishCrawl(data.total);
        } else if (data.type === 'start_search_ui') {
            window.startSearchUI();
        } else if (data.type === 'finish_search') {
            window.finishSearch(data.results, data.error, data.is_warning);
        }
    };
}

function switchTab(tabId) {
    document.querySelectorAll('.tab-btn').forEach(btn => btn.classList.remove('active'));
    document.querySelectorAll('.tab-content').forEach(content => content.classList.remove('active'));
    
    event.currentTarget.classList.add('active');
    document.getElementById('tab-' + tabId).classList.add('active');
}

function startCrawl() {
    const url = document.getElementById('url').value.trim();
    const keyword = document.getElementById('keyword').value.trim();
    const mode = document.getElementById('mode').value;

    if (!url) {
        alert("Please enter a URL.");
        return;
    }

    document.getElementById('btn-run').disabled = true;
    document.getElementById('btn-stop').disabled = false;
    
    document.getElementById('crawler-log').innerHTML = '';
    document.getElementById('crawler-matches').innerText = 'Matches found: 0';
    document.getElementById('crawler-progress').style.width = '0%';
    
    // reset search tab
    document.getElementById('search-log').innerHTML = '';
    document.getElementById('search-matches').innerText = 'Matches found: 0';
    document.getElementById('search-badge').classList.add('hidden');
    document.getElementById('search-status').innerText = 'Starting...';
    document.getElementById('btn-save-crawler').disabled = true;
    document.getElementById('btn-save-search').disabled = true;

    pywebview.api.start_crawl(url, keyword, mode);
}

function stopCrawl() {
    pywebview.api.stop_crawl();
    document.getElementById('btn-run').disabled = false;
    document.getElementById('btn-stop').disabled = true;
    document.getElementById('crawler-status').innerText = 'Stopped';
}

window.updateStatus = function(msg) {
    const log = document.getElementById('crawler-log');
    log.insertAdjacentHTML('beforeend', `<div>${msg}</div>`);
    log.scrollTop = log.scrollHeight;
    document.getElementById('crawler-status').innerText = 'Running...';
};

window.updateProgress = function(val) {
    document.getElementById('crawler-progress').style.width = `${val * 100}%`;
};

let crawlerMatches = 0;
window.addCrawlResult = function(res) {
    crawlerMatches++;
    document.getElementById('crawler-matches').innerText = `Matches found: ${crawlerMatches}`;
    const log = document.getElementById('crawler-log');
    log.insertAdjacentHTML('beforeend', `
        <div class="result-item">
            <div class="result-title">Found Match (${res.keyword})</div>
            <a href="${res.matched_url}" target="_blank" class="result-url">${res.matched_url}</a>
            <div class="result-snippet">${res.content ? res.content.substring(0, 100) + '...' : ''}</div>
        </div>
    `);
    log.scrollTop = log.scrollHeight;
};

window.finishCrawl = function(total) {
    document.getElementById('btn-run').disabled = false;
    document.getElementById('btn-stop').disabled = true;
    document.getElementById('crawler-status').innerText = 'Completed';
    document.getElementById('btn-save-crawler').disabled = (crawlerMatches === 0);
};

window.startSearchUI = function() {
    document.getElementById('search-status').innerText = 'Searching DuckDuckGo...';
};

window.finishSearch = function(results, error, isWarning) {
    const badge = document.getElementById('search-badge');
    badge.classList.remove('hidden', 'success');
    
    const count = results ? results.length : 0;
    
    if (error || isWarning || count === 0) {
        badge.innerText = '0';
        // red badge (danger is default in CSS)
        document.getElementById('search-status').innerText = `Completed - 0 result(s)`;
        document.getElementById('search-matches').innerText = `Matches found: 0`;
        
        if (error) {
            document.getElementById('search-log').innerHTML = `<div style="color:var(--danger)">Error: ${error}</div>`;
        } else {
            document.getElementById('search-log').innerHTML = `<div>No matches found.</div>`;
        }
    } else {
        badge.innerText = count.toString();
        badge.classList.add('success');
        document.getElementById('search-status').innerText = `Completed - ${count} result(s)`;
        document.getElementById('search-matches').innerText = `Matches found: ${count}`;
        document.getElementById('btn-save-search').disabled = false;
        
        let html = '';
        results.forEach(r => {
            html += `
            <div class="result-item">
                <div class="result-title">${r.title}</div>
                <a href="${r.url}" target="_blank" class="result-url">${r.url}</a>
                <div class="result-snippet">${r.snippet}</div>
            </div>`;
        });
        document.getElementById('search-log').innerHTML = html;
    }
};

function saveCrawlerResults() {
    pywebview.api.save_crawl_results().then(res => {
        if (res) alert("Results saved successfully!");
    });
}

function saveSearchResults() {
    pywebview.api.save_search_results().then(res => {
        if (res) alert("Results saved successfully!");
    });
}
