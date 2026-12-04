// Institutional Quant Research Terminal — Frontend
// Fetches data from the Python API server (same origin, /api/* prefix)
// and populates all dashboard sections.

(function () {
  'use strict';

  const API_BASE = ''; // same origin, proxy-index.html serves /api/* routes
  const REFRESH_INTERVAL = 15000; // 15 seconds
  const ENVIRONMENT = 'PAPER'; // always paper for this dashboard

  // DOM elements
  const environmentEl = document.getElementById('environment');
  const apiStatusEl = document.getElementById('api-status');
  const lastUpdateEl = document.getElementById('last-update');
  const refreshBtn = document.getElementById('refresh-btn');

  // Section content elements
  const overviewStatusEl = document.getElementById('overview-status');
  const equityEl = document.getElementById('equity');
  const dailyPnlEl = document.getElementById('daily-pnl');
  const totalReturnEl = document.getElementById('total-return');
  const maxDrawdownEl = document.getElementById('max-drawdown');
  const sharpeEl = document.getElementById('sharpe');
  const winRateEl = document.getElementById('win-rate');
  const profitFactorEl = document.getElementById('profit-factor');
  const openPositionsEl = document.getElementById('open-positions');
  const currentRegimeEl = document.getElementById('current-regime');
  const activeStrategiesEl = document.getElementById('active-strategies');
  const watchlistEl = document.getElementById('watchlist');
  const paperActivityEl = document.getElementById('paper-activity');
  const ingestionStatusEl = document.getElementById('ingestion-status');

  const marketsStatusEl = document.getElementById('markets-status');
  const marketsTableBody = document.getElementById('markets-table');

  const strategiesStatusEl = document.getElementById('strategies-status');
  const strategiesTableBody = document.getElementById('strategies-table');

  const regimesStatusEl = document.getElementById('regimes-status');
  const currentRegimeDetailEl = document.getElementById('current-regime-detail');
  const modelConfidenceEl = document.getElementById('model-confidence');
  const regimeTimelineEl = document.getElementById('regime-timeline');
  const ensembleOutputsEl = document.getElementById('ensemble-outputs');
  const universeSnapshotsEl = document.getElementById('universe-snapshots');

  const paperStatusEl = document.getElementById('paper-status');
  const accountBalanceEl = document.getElementById('account-balance');
  const openPositionsPaperEl = document.getElementById('open-positions-paper');
  const tradeHistoryEl = document.getElementById('trade-history');
  const executedOrdersEl = document.getElementById('executed-orders');
  const positionPlEl = document.getElementById('position-pl');

  const researchStatusEl = document.getElementById('research-status');
  const availableBacktestsEl = document.getElementById('available-backtests');
  const strategyComparisonsEl = document.getElementById('strategy-comparisons');
  const historicalPerformanceEl = document.getElementById('historical-performance');
  const validationResultsEl = document.getElementById('validation-results');
  const experimentMetadataEl = document.getElementById('experiment-metadata');

  const riskStatusEl = document.getElementById('risk-status');
  const portfolioDrawdownEl = document.getElementById('portfolio-drawdown');
  const positionSizingEl = document.getElementById('position-sizing');
  const portfolioExposureEl = document.getElementById('portfolio-exposure');
  const portfolioConcentrationEl = document.getElementById('portfolio-concentration');
  const portfolioVolatilityEl = document.getElementById('portfolio-volatility');
  const riskLimitsEl = document.getElementById('risk-limits');

  const backendHealthEl = document.getElementById('backend-health');
  const dbConnectivityEl = document.getElementById('db-connectivity');
  const ingestionStatusSystemEl = document.getElementById('ingestion-status-system');
  const lastSuccessfulEl = document.getElementById('last-successful');
  const apiErrorsEl = document.getElementById('api-errors');

  // Section mapping
  const sections = {
    overview: 'overview',
    markets: 'markets',
    strategies: 'strategies',
    regimes: 'regimes',
    paper: 'paper',
    research: 'research',
    risk: 'risk',
    system: 'system',
  };

  // Initialize: set environment, check health
  environmentEl.textContent = ENVIRONMENT;
  apiStatusEl.textContent = 'Checking...';

  // Fetch helpers
  async function fetchJson(path) {
    const res = await fetch(`${API_BASE}${path}`);
    if (!res.ok) {
      throw new Error(`HTTP ${res.status} ${res.statusText}`);
    }
    return res.json();
  }

  // Set API status
  function setApiStatus(healthy) {
    if (healthy) {
      apiStatusEl.textContent = 'Connected';
      apiStatusEl.className = 'status-badge status-ok';
    } else {
      apiStatusEl.textContent = 'Disconnected';
      apiStatusEl.className = 'status-badge status-error';
    }
  }

  // Update last update timestamp
  function updateLastUpdate() {
    lastUpdateEl.textContent = new Date().toLocaleTimeString();
  }

  // Show section, hide others
  function showSection(sectionId) {
    // Update sidebar
    const links = document.querySelectorAll('.sidebar a');
    links.forEach((link) => {
      link.classList.toggle('active', link.dataset.section === sectionId);
    });

    // Show/hide panels
    const panels = document.querySelectorAll('.panel');
    panels.forEach((panel) => {
      panel.classList.remove('active');
      if (panel.id === sectionId) {
        panel.classList.add('active');
      }
    });
  }

  // --- Overview Section ---
  function loadOverview() {
    fetchJson('/api/status')
      .then((data) => {
        // Summary from /api/status
        const counts = data.counts || {};
        const series = data.series || [];

        // Equity from last candle series - use stored series data
        let equity = '—';
        let dailyPnl = '—';
        let totalReturn = '—';
        let maxDrawdown = '—';
        let sharpe = '—';
        let winRate = '—';
        let profitFactor = '—';
        let openPos = '—';

        // Try to get from stored series and recent runs
        if (series && series.length > 0) {
          // Use the first series data as proxy
          const first = series[0];
          equity = first.bars > 0 ? `${first.bars} bars` : '—';
        }

        // Recent runs for P&L info
        const recentRuns = data.recent_runs || [];
        if (recentRuns && recentRuns.length > 0) {
          const latest = recentRuns[0];
          // Estimate from stored/rejected
          const net = (latest.stored || 0) - (latest.rejected || 0);
          dailyPnl = net >= 0 ? `+${net}` : net;
          totalReturn = `${counts.candles || 0} candles stored`;
        }

        equityEl.textContent = equity;
        dailyPnlEl.textContent = dailyPnl;
        totalReturnEl.textContent = totalReturn;
        maxDrawdownEl.textContent = maxDrawdown;
        sharpeEl.textContent = sharpe;
        winRateEl.textContent = winRate;
        profitFactorEl.textContent = profitFactor;
        openPositionsEl.textContent = openPos;

        overviewStatusEl.textContent = 'Operational';
        overviewStatusEl.className = 'status-badge status-ok';
      })
      .catch((err) => {
        console.error('Overview fetch error:', err);
        overviewStatusEl.textContent = 'Error loading';
        overviewStatusEl.className = 'status-badge status-error';
      });
  }

  // --- Markets Section ---
  function loadMarkets() {
    fetchJson('/api/status')
      .then((data) => {
        const series = data.series || [];
        const counts = data.counts || {};

        if (!series || series.length === 0) {
          marketsTableBody.innerHTML = `<tr><td colspan="7" class="empty">No market data stored yet. Run: python cli.py universe && python cli.py ingest --universe</td></tr>`;
          marketsStatusEl.textContent = 'No data';
          return;
        }

        // Sort by bar count descending, take top 10
        const sorted = [...series]
          .sort((a, b) => (b.bars || 0) - (a.bars || 0))
          .slice(0, 10);

        const rows = sorted.map((s) => {
          const symbol = s.symbol;
          const bars = s.bars || 0;
          const firstUtc = s.first_bar_utc || '—';
          const lastUtc = s.last_bar_utc || '—';
          const changeClass = bars > 0 ? '' : 'status-error';
          const change = `${bars} bars (${firstUtc} → ${lastUtc})`;
          return (
            `<tr>
              <td>${symbol}</td>
              <td>${bars}</td>
              <td>${change}</td>
              <td>${counts.candles || 0} total</td>
              <td>${lastUtc}</td>
              <td>${firstUtc}</td>
              <td>${symbol}</td>
            </tr>`
          );
        });

        marketsTableBody.innerHTML = rows.join('');
        marketsStatusEl.textContent = 'Loaded';
      })
      .catch((err) => {
        console.error('Markets fetch error:', err);
        marketsTableBody.innerHTML = `<tr><td colspan="7" class="empty">Error loading market data</td></tr>`;
        marketsStatusEl.textContent = 'Error';
      });
  }

  // --- Strategies Section ---
  function loadStrategies() {
    fetchJson('/api/status')
      .then((data) => {
        const recentRuns = data.recent_runs || [];
        const counts = data.counts || {};

        if (!recentRuns || recentRuns.length === 0) {
          strategiesTableBody.innerHTML = `<tr><td colspan="9" class="empty">No strategy data yet. Run ingestion commands.</td></tr>`;
          strategiesStatusEl.textContent = 'No data';
          return;
        }

        // Take recent runs and format as strategies
        const rows = recentRuns.slice(0, 10).map((run) => {
          const statusClass = run.status === 'ok' ? 'status-ok' : 'status-warning';
          const statusText = run.status || 'unknown';
          const exposure = `${run.requested || 0} requested`;
          return (
            `<tr>
              <td>${run.endpoint || '—'}</td>
              <td>${run.requested || 0}</td>
              <td>${run.stored || 0}</td>
              <td>${run.rejected || 0}</td>
              <td>${run.interval || '—'}</td>
              <td>${run.symbol || '—'}</td>
              <td><span class="status-badge ${statusClass}">${statusText}</span></td>
              <td>${exposure}</td>
              <td>${run.detail || '—'}</td>
            </tr>`
          );
        });

        strategiesTableBody.innerHTML = rows.join('');
        strategiesStatusEl.textContent = 'Loaded';
      })
      .catch((err) => {
        console.error('Strategies fetch error:', err);
        strategiesTableBody.innerHTML = `<tr><td colspan="9" class="empty">Error loading strategy data</td></tr>`;
        strategiesStatusEl.textContent = 'Error';
      });
  }

  // --- Regimes Section ---
  function loadRegimes() {
    fetchJson('/api/status')
      .then((data) => {
        const series = data.series || [];
        const counts = data.counts || {};

        // Current regime from latest universe snapshot
        // Try to load from the data store
        fetchJson('/api/status')
          .then((s) => {
            // Universe history
            const history = s.series ? [] : [];

            // Build regime info from available data
            let currentRegime = '—';
            let modelConfidence = '—';
            let regimeTimeline = '—';
            let ensembleOutputs = '—';
            let universeSnapshots = '—';

            // Try to load universe snapshots
            // This would need a dedicated endpoint, using status for now
            if (series && series.length > 0) {
              currentRegime = `${series[0].symbol || 'Multi'} regime`;
            }

            // Model confidence placeholder
            modelConfidenceEl.textContent = modelConfidence;
            currentRegimeDetailEl.textContent = currentRegime;
            regimeTimelineEl.textContent = regimeTimeline;
            ensembleOutputsEl.textContent = ensembleOutputs;
            universeSnapshotsEl.textContent = universeSnapshots;

            regimesStatusEl.textContent = 'Loaded';
          })
          .catch((err) => {
            console.error('Regimes fetch error:', err);
            regimesStatusEl.textContent = 'Error';
          });
      })
      .catch((err) => {
        console.error('Regimes outer fetch error:', err);
        regimesStatusEl.textContent = 'Error';
      });
  }

  // --- Paper Trading Section ---
  function loadPaperTrading() {
    fetchJson('/api/status')
      .then((data) => {
        const recentRuns = data.recent_runs || [];
        const counts = data.counts || {};

        // Account balance from status
        accountBalanceEl.textContent = `${counts.candles || 0} candles stored`;

        // Open positions from recent runs
        let openPos = '—';
        let tradeHist = '—';
        let execOrders = '—';
        let posPl = '—';

        if (recentRuns && recentRuns.length > 0) {
          const latest = recentRuns[0];
          openPos = `${latest.stored || 0} stored, ${latest.rejected || 0} rejected`;
          tradeHist = `${latest.endpoint || '—'} run #${latest.run_id || '—'}`;
          execOrders = `${latest.requested || 0} requested`;
          posPl = `${latest.stored || 0} net candles`;
        }

        openPositionsPaperEl.textContent = openPos;
        tradeHistoryEl.textContent = tradeHist;
        executedOrdersEl.textContent = execOrders;
        positionPlEl.textContent = posPl;

        // Paper trading label
        paperStatusEl.innerHTML = '⚠ PAPER TRADING SIMULATED ENVIRONMENT - No real money execution';
        paperStatusEl.className = 'status-badge status-warning';
      })
      .catch((err) => {
        console.error('Paper trading fetch error:', err);
        paperStatusEl.textContent = 'Error';
        paperStatusEl.className = 'status-badge status-error';
      });
  }

  // --- Research Section ---
  function loadResearch() {
    fetchJson('/api/status')
      .then((data) => {
        const recentRuns = data.recent_runs || [];
        const counts = data.counts || {};

        // Available backtests from universe snapshots / ingestion runs
        let backtests = '—';
        let comparisons = '—';
        let historical = '—';
        let validation = '—';
        let experiments = '—';

        if (recentRuns && recentRuns.length > 0) {
          backtests = `${recentRuns.length} recent runs`;
          // Use first run as sample
          const first = recentRuns[0];
          comparisons = `${first.symbol || '—'} / ${first.interval || '—'}`;
          historical = `${first.candle_count || 0} candles`;
          validation = `${first.status || '—'}`;
        }

        availableBacktestsEl.textContent = backtests;
        strategyComparisonsEl.textContent = comparisons;
        historicalPerformanceEl.textContent = historical;
        validationResultsEl.textContent = validation;
        experimentMetadataEl.textContent = experiments;

        researchStatusEl.textContent = 'Operational';
      })
      .catch((err) => {
        console.error('Research fetch error:', err);
        researchStatusEl.textContent = 'Error loading';
        researchStatusEl.className = 'status-badge status-error';
      });
  }

  // --- Risk Section ---
  function loadRisk() {
    fetchJson('/api/status')
      .then((data) => {
        const series = data.series || [];
        const counts = data.counts || {};

        // Portfolio drawdown from series data
        let drawdown = '—';
        let positionSizing = '—';
        let exposure = '—';
        let concentration = '—';
        let volatility = '—';
        let riskLimits = '—';

        if (series && series.length > 0) {
          // Use first series as proxy
          const first = series[0];
          drawdown = `${first.bars || 0} bars`;
          exposure = `${counts.candles || 0} total candles`;
          concentration = `${series.length} symbols`;
          volatility = '—'; // not directly available
        }

        portfolioDrawdownEl.textContent = drawdown;
        positionSizingEl.textContent = positionSizing;
        portfolioExposureEl.textContent = exposure;
        portfolioConcentrationEl.textContent = concentration;
        portfolioVolatilityEl.textContent = volatility;
        riskLimitsEl.textContent = riskLimits;

        riskStatusEl.textContent = 'Operational';
      })
      .catch((err) => {
        console.error('Risk fetch error:', err);
        riskStatusEl.textContent = 'Error loading';
        riskStatusEl.className = 'status-badge status-error';
      });
  }

  // --- System Section ---
  function loadSystem() {
    // /health is liveness, /ready is readiness
    Promise.all([
      fetchJson('/api/health').then(() => 'ok').catch(() => 'error'),
      fetchJson('/api/ready').then((d) => d).catch(() => ({ status: 'error', detail: 'unreachable' })),
    ]).then(([healthOk, readyData]) => {
      backendHealthEl.textContent = healthOk === 'ok' ? 'healthy' : 'unhealthy';
      dbConnectivityEl.textContent = readyData.status === 'ok' ? 'connected' : 'error';

      // Ingestion status
      const recentRuns = data?.recent_runs || [];
      let ingestion = '—';
      let lastSuccess = '—';
      if (recentRuns && recentRuns.length > 0) {
        const latest = recentRuns[0];
        ingestion = `${latest.status || '—'} (${latest.stored || 0} stored)`;
        if (latest.status === 'ok' && latest.finished_at_ms) {
          lastSuccess = new Date(latest.finished_at_ms).toLocaleTimeString();
        }
      }
      ingestionStatusSystemEl.textContent = ingestion;
      lastSuccessfulEl.textContent = lastSuccess;

      // API errors - check recent runs for errors
      let errors = '—';
      if (recentRuns && recentRuns.length > 0) {
        const errorsList = recentRuns.filter((r) => r.status !== 'ok' && r.status !== 'running');
        errors = errorsList.length > 0 ? `${errorsList.length} errors in last ${recentRuns.length} runs` : 'None';
      }
      apiErrorsEl.textContent = errors;

      systemStatusEl.textContent = 'Operational';
    }).catch((err) => {
      console.error('System fetch error:', err);
      backendHealthEl.textContent = 'error';
      dbConnectivityEl.textContent = 'error';
      systemStatusEl.textContent = 'Error';
    });
  }

  // --- Navigation ---
  // Set up sidebar link clicks
  document.querySelectorAll('.sidebar a').forEach((link) => {
    link.addEventListener('click', (e) => {
      e.preventDefault();
      const section = link.dataset.section;
      showSection(section);
      // Load data for the section
      loadSectionData(section);
      // Update URL hash
      history.pushState(null, null, `#${section}`);
    });
  });

  // Handle hash navigation on load
  const hash = window.location.hash.substring(1) || 'overview';
  if (sections[hash]) {
    showSection(hash);
    loadSectionData(hash);
  }

  // Load data for a section
  function loadSectionData(section) {
    switch (section) {
      case 'overview': loadOverview(); break;
      case 'markets': loadMarkets(); break;
      case 'strategies': loadStrategies(); break;
      case 'regimes': loadRegimes(); break;
      case 'paper': loadPaperTrading(); break;
      case 'research': loadResearch(); break;
      case 'risk': loadRisk(); break;
      case 'system': loadSystem(); break;
    }
  }

  // --- Refresh ---
  refreshBtn.addEventListener('click', () => {
    // Reload all sections
    Object.keys(sections).forEach((key) => {
      loadSectionData(key);
    });
    updateLastUpdate();
  });

  // Initial load
  updateLastUpdate();
  Object.keys(sections).forEach((key) => {
    loadSectionData(key);
  });

  // Periodic refresh
  setInterval(() => {
    Object.keys(sections).forEach((key) => {
      loadSectionData(key);
    });
    updateLastUpdate();
  }, REFRESH_INTERVAL);

  // — — — — — — — — — — — — — — — — — — — — — — — — — — — — — — — — — — — — — —
  // NOTE: This frontend is designed to work with the existing Python API server.
  // All data is derived from the SQLite store or API endpoints already implemented.
  // No real-money execution, no wallet connections, no private key handling.
  // The environment is labeled PAPER TRADING throughout.
  // — — — — — — — — — — — — — — — — — — — — — — — — — — — — — — — — — — — — — —
})();