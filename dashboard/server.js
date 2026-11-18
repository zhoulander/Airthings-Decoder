
"use strict";

const http = require("http");
const fs = require("fs");
const path = require("path");
const { spawn } = require("child_process");

// --------------------------------------------------
// Paths
// --------------------------------------------------

const PROJECT_DIR = path.resolve(__dirname, "..");
const PUBLIC_DIR = path.join(__dirname, "public");
const HISTORY_DIR = path.join(PROJECT_DIR, "history");

const DEVICES_FILE = path.join(PROJECT_DIR, "devices.json");
const CONFIG_FILE = path.join(__dirname, "server_config.json");
const QUERY_SCRIPT = path.join(PROJECT_DIR, "QueryWave.py");
const PYTHON = path.join(PROJECT_DIR, ".venv", "bin", "python");

// --------------------------------------------------
// Configuration
// --------------------------------------------------

const DEFAULT_CONFIG = {
  port: 3000,
  history_interval_minutes: 60,
  history_hours: 3,
  device_connect_delay_seconds: 5
};

function load_config() {
  try {
    const saved_config = JSON.parse(
      fs.readFileSync(CONFIG_FILE, "utf8")
    );

    return { ...DEFAULT_CONFIG, ...saved_config };
  } catch {
    fs.writeFileSync(
      CONFIG_FILE,
      JSON.stringify(DEFAULT_CONFIG, null, 2)
    );

    return { ...DEFAULT_CONFIG };
  }
}

let config = load_config();

// --------------------------------------------------
// Device registry
// --------------------------------------------------

function load_devices() {
  try {
    const data = JSON.parse(
      fs.readFileSync(DEVICES_FILE, "utf8")
    );

    return Array.isArray(data.devices) ? data.devices : [];
  } catch (err) {
    console.error("Failed to load devices.json:", err.message);
    return [];
  }
}

function is_device_enabled(device) {
  return device.enabled !== false;
}

function history_filename(device) {
  return `${device.model_id}_${device.serial}.json`;
}

function acp_filename(device) {
  return `${device.model_id}_${device.serial}_acp.json`;
}

// --------------------------------------------------
// Data readers
// --------------------------------------------------

function read_json_file(file_path) {
  try {
    return JSON.parse(fs.readFileSync(file_path, "utf8"));
  } catch {
    return null;
  }
}

function read_json_lines(file_path) {
  try {
    const lines = fs.readFileSync(file_path, "utf8")
      .split(/\r?\n/)
      .filter(line => line.trim());

    const records = [];

    for (const line of lines) {
      try {
        records.push(JSON.parse(line));
      } catch (err) {
        console.warn("Skipping malformed JSONL record:", err.message);
      }
    }

    return records;
  } catch {
    return [];
  }
}

function get_history_records(history) {
  if (!history || !Array.isArray(history.blocks)) {
    return [];
  }

  return history.blocks.flatMap(block =>
    Array.isArray(block.records) ? block.records : []
  );
}

function get_record_timestamp(record) {
  // Wave+ has individual timestamps.
  // Wave Mini currently uses its block timestamp.
  const timestamp = record.timestamp ?? record.block_timestamp;

  return Number.isFinite(Number(timestamp))
    ? Number(timestamp)
    : null;
}

function get_latest_record(records) {
  let latest_record = null;
  let latest_timestamp = -Infinity;

  for (const record of records) {
    const timestamp = get_record_timestamp(record);

    if (timestamp === null || timestamp <= 0) {
      continue;
    }

    if (timestamp > latest_timestamp) {
      latest_timestamp = timestamp;
      latest_record = record;
    }
  }

  return latest_record;
}

// --------------------------------------------------
// Device data
// --------------------------------------------------

function get_device_data(device) {
  const history_path = path.join(
    HISTORY_DIR,
    history_filename(device)
  );

  const history = read_json_file(history_path);
  const records = get_history_records(history);

  let acp = [];

  if (device.model === "WaveMini") {
    acp = read_json_lines(
      path.join(HISTORY_DIR, acp_filename(device))
    );
  }

  return {
    device,
    history,
    records,
    acp
  };
}

function get_device_summary(device) {
  const history = read_json_file(
    path.join(HISTORY_DIR, history_filename(device))
  );

  const records = get_history_records(history);
  const latest_record = get_latest_record(records);

  let latest_acp = null;

  if (device.model === "WaveMini") {
    const acp_records = read_json_lines(
      path.join(HISTORY_DIR, acp_filename(device))
    );

    latest_acp = acp_records.length
      ? acp_records[acp_records.length - 1]
      : null;
  }

  return {
    device,
    enabled: is_device_enabled(device),
    history: {
      record_count: records.length,
      block_count: history?.blocks?.length ?? 0,
      last_fetched_at_utc:
        history?.retrieval?.last_fetched_at_utc ?? null
    },
    latest_record,
    latest_acp
  };
}

// --------------------------------------------------
// Job queue
// --------------------------------------------------

const job_queue = [];
let active_job = null;
let job_counter = 0;

const job_history = [];
const MAX_JOB_HISTORY = 30;

function create_job(type, options = {}) {
  const job = {
    id: ++job_counter,
    type,
    serial: options.serial || null,
    full: Boolean(options.full),
    hours: options.hours ?? config.history_hours,
    status: "queued",
    created_at: new Date().toISOString(),
    started_at: null,
    finished_at: null,
    exit_code: null,
    error: null,
    output: []
  };

  job_queue.push(job);
  job_history.unshift(job);

  if (job_history.length > MAX_JOB_HISTORY) {
    job_history.length = MAX_JOB_HISTORY;
  }

  process_queue();

  return job;
}

function append_output(job, output_text) {
  const lines = String(output_text)
    .split(/\r?\n/)
    .filter(Boolean);

  job.output.push(...lines);

  if (job.output.length > 200) {
    job.output.splice(0, job.output.length - 200);
  }

  console.log(`[Job ${job.id}] ${String(output_text).trimEnd()}`);
}

function build_query_args(job) {
  const args = [];

  if (job.serial) {
    args.push("--serial", job.serial);
  }

  if (job.full) {
    args.push("--full");
  } else {
    args.push("--hours", String(job.hours));
  }

  return args;
}

function process_queue() {
  if (active_job || job_queue.length === 0) {
    return;
  }

  const job = job_queue.shift();
  active_job = job;

  run_job(job);
}

function run_job(job) {
  job.status = "running";
  job.started_at = new Date().toISOString();

  const args = [QUERY_SCRIPT, ...build_query_args(job)];

  append_output(
    job,
    `Starting: ${PYTHON} ${args.join(" ")}`
  );

  const child = spawn(PYTHON, args, {
    cwd: PROJECT_DIR,
    env: process.env
  });

  job.pid = child.pid;

  child.stdout.on("data", data => {
    append_output(job, data.toString());
  });

  child.stderr.on("data", data => {
    append_output(job, data.toString());
  });

  child.on("error", err => {
    if (job.status !== "running") return;

    job.status = "failed";
    job.error = err.message;
    job.finished_at = new Date().toISOString();
    job.exit_code = null;

    append_output(job, `Process error: ${err.message}`);
    finish_job(job);
  });

  child.on("close", code => {
    if (job.status !== "running") return;

    job.exit_code = code;
    job.status = code === 0 ? "completed" : "failed";
    job.finished_at = new Date().toISOString();

    if (code !== 0) {
      job.error = `QueryWave exited with code ${code}`;
    }

    append_output(job, `Finished with exit code ${code}`);
    finish_job(job);
  });
}

function finish_job(job) {
  active_job = null;

  setTimeout(
    process_queue,
    Math.max(0, config.device_connect_delay_seconds) * 1000
  );
}

// --------------------------------------------------
// Scheduling
// --------------------------------------------------

let history_timer = null;
let next_history_run = null;

function schedule_history() {
  if (history_timer) {
    clearInterval(history_timer);
  }

  const interval_ms =
    Math.max(1, config.history_interval_minutes) * 60 * 1000;

  next_history_run = Date.now() + interval_ms;

  history_timer = setInterval(() => {
    console.log("Scheduled history collection starting...");

    create_job("scheduled-history");

    next_history_run = Date.now() + interval_ms;
  }, interval_ms);
}

function start_scheduler() {
  schedule_history();

  // Initial collection after server startup.
  create_job("startup");
}

// --------------------------------------------------
// HTTP helpers
// --------------------------------------------------

function send_json(res, status, data) {
  res.writeHead(status, {
    "Content-Type": "application/json; charset=utf-8",
    "Cache-Control": "no-cache"
  });

  res.end(JSON.stringify(data));
}

function read_request_body(req) {
  return new Promise((resolve, reject) => {
    let body = "";

    req.on("data", chunk => {
      body += chunk;

      if (body.length > 64 * 1024) {
        reject(new Error("Request body too large"));
        req.destroy();
      }
    });

    req.on("end", () => resolve(body));
    req.on("error", reject);
  });
}

// --------------------------------------------------
// Status
// --------------------------------------------------

function get_status() {
  return {
    uptime_seconds: Math.floor(process.uptime()),
    timestamp: new Date().toISOString(),
    config,

    devices: load_devices().length,
    enabled_devices: load_devices().filter(is_device_enabled).length,

    queue_length: job_queue.length,

    active_job: active_job
      ? {
          id: active_job.id,
          type: active_job.type,
          serial: active_job.serial,
          status: active_job.status,
          started_at: active_job.started_at
        }
      : null,

    next_history_run: next_history_run
      ? new Date(next_history_run).toISOString()
      : null
  };
}

// --------------------------------------------------
// API
// --------------------------------------------------

async function handle_api(req, res, pathname) {
  const devices = load_devices();

  // ----------------------------------------------
  // GET /api/devices
  // Full registry, including disabled devices.
  // ----------------------------------------------

  if (req.method === "GET" && pathname === "/api/devices") {
    return send_json(res, 200, devices);
  }

  // ----------------------------------------------
  // GET /api/data
  // Compact overview. No full history payloads.
  // ----------------------------------------------

  if (req.method === "GET" && pathname === "/api/data") {
    return send_json(
      res,
      200,
      devices.map(get_device_summary)
    );
  }

  // ----------------------------------------------
  // GET /api/status
  // ----------------------------------------------

  if (req.method === "GET" && pathname === "/api/status") {
    return send_json(res, 200, get_status());
  }

  // ----------------------------------------------
  // GET /api/jobs
  // ----------------------------------------------

  if (req.method === "GET" && pathname === "/api/jobs") {
    return send_json(res, 200, {
      active: active_job,
      queued: job_queue,
      recent: job_history
    });
  }

  // ----------------------------------------------
  // GET /api/config
  // ----------------------------------------------

  if (req.method === "GET" && pathname === "/api/config") {
    return send_json(res, 200, config);
  }

  // ----------------------------------------------
  // POST /api/config
  // ----------------------------------------------

  if (req.method === "POST" && pathname === "/api/config") {
    try {
      const body = await read_request_body(req);
      const incoming = JSON.parse(body);

      config = { ...config, ...incoming };

      fs.writeFileSync(
        CONFIG_FILE,
        JSON.stringify(config, null, 2)
      );

      schedule_history();

      return send_json(res, 200, {
        success: true,
        config
      });
    } catch (err) {
      return send_json(res, 400, {
        success: false,
        error: err.message
      });
    }
  }

  // ----------------------------------------------
  // POST /api/query
  // Query all enabled devices.
  // Python dispatcher handles enabled filtering.
  // ----------------------------------------------

  if (req.method === "POST" && pathname === "/api/query") {
    const job = create_job("manual-query");

    return send_json(res, 202, job);
  }

  // ----------------------------------------------
  // POST /api/query/full
  // Full history for all enabled devices.
  // ----------------------------------------------

  if (req.method === "POST" && pathname === "/api/query/full") {
    const job = create_job("manual-full-history", {
      full: true
    });

    return send_json(res, 202, job);
  }

  // ----------------------------------------------
  // Per-device routes
  // ----------------------------------------------

  const device_match = pathname.match(
    /^\/api\/device\/([^/]+)$/
  );

  if (req.method === "GET" && device_match) {
    const serial = decodeURIComponent(device_match[1]);
    const device = devices.find(d => d.serial === serial);

    if (!device) {
      return send_json(res, 404, {
        error: "Device not found"
      });
    }

    // Full history is loaded only for this device.
    return send_json(res, 200, get_device_data(device));
  }

  // ----------------------------------------------
  // Per-device routine query
  // ----------------------------------------------

  const query_match = pathname.match(
    /^\/api\/query\/([^/]+)$/
  );

  if (req.method === "POST" && query_match) {
    const serial = decodeURIComponent(query_match[1]);
    const device = devices.find(d => d.serial === serial);

    if (!device) {
      return send_json(res, 404, {
        error: "Device not found"
      });
    }

    if (!is_device_enabled(device)) {
      return send_json(res, 409, {
        error: "Device is disabled"
      });
    }

    const job = create_job("manual-device-query", {
      serial
    });

    return send_json(res, 202, job);
  }

  // ----------------------------------------------
  // Per-device full history query
  // ----------------------------------------------

  const full_match = pathname.match(
    /^\/api\/query\/full\/([^/]+)$/
  );

  if (req.method === "POST" && full_match) {
    const serial = decodeURIComponent(full_match[1]);
    const device = devices.find(d => d.serial === serial);

    if (!device) {
      return send_json(res, 404, {
        error: "Device not found"
      });
    }

    if (!is_device_enabled(device)) {
      return send_json(res, 409, {
        error: "Device is disabled"
      });
    }

    const job = create_job("manual-device-full-history", {
      serial,
      full: true
    });

    return send_json(res, 202, job);
  }

  return send_json(res, 404, {
    error: "API endpoint not found"
  });
}

// --------------------------------------------------
// Static file serving
// --------------------------------------------------

const MIME_TYPES = {
  ".html": "text/html; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".js": "application/javascript; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".svg": "image/svg+xml",
  ".png": "image/png",
  ".jpg": "image/jpeg",
  ".ico": "image/x-icon"
};

function serve_static(req, res, pathname) {
  const decoded_path = decodeURIComponent(pathname);

  const file_path = path.resolve(
    PUBLIC_DIR,
    `.${decoded_path}`
  );

  const relative_path = path.relative(PUBLIC_DIR, file_path);

  if (
    relative_path.startsWith("..") ||
    path.isAbsolute(relative_path)
  ) {
    res.writeHead(403);
    return res.end("Forbidden");
  }

  fs.readFile(file_path, (err, data) => {
    if (err) {
      res.writeHead(404);
      return res.end("Not found");
    }

    const extension = path.extname(file_path);

    res.writeHead(200, {
      "Content-Type":
        MIME_TYPES[extension] || "application/octet-stream"
    });

    res.end(data);
  });
}

// --------------------------------------------------
// HTTP server
// --------------------------------------------------

const server = http.createServer(async (req, res) => {
  let url;

  try {
    url = new URL(
      req.url,
      `http://${req.headers.host || "localhost"}`
    );
  } catch {
    res.writeHead(400);
    return res.end("Bad request");
  }

  if (url.pathname.startsWith("/api/")) {
    try {
      await handle_api(req, res, url.pathname);
    } catch (err) {
      console.error("API error:", err);

      if (!res.headersSent) {
        send_json(res, 500, {
          error: "Internal server error"
        });
      }
    }

    return;
  }

  try {
    serve_static(req, res, url.pathname);
  } catch {
    res.writeHead(400);
    res.end("Bad request");
  }
});

// --------------------------------------------------
// Start server
// --------------------------------------------------

server.listen(config.port, () => {
  console.log("---------------------------------------");
  console.log(" Airthings Dashboard Server");
  console.log("---------------------------------------");
  console.log(` Port: ${config.port}`);
  console.log(` Project: ${PROJECT_DIR}`);
  console.log(` History: ${HISTORY_DIR}`);
  console.log("---------------------------------------");

  start_scheduler();
});

// --------------------------------------------------
// Graceful shutdown
// --------------------------------------------------

function shutdown() {
  console.log("Shutting down dashboard server...");

  if (history_timer) {
    clearInterval(history_timer);
  }

  server.close(() => process.exit(0));
}

process.on("SIGINT", shutdown);
process.on("SIGTERM", shutdown);
