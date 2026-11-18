
"use strict";

const http = require("http");
const fs = require("fs");
const path = require("path");
const { spawn } = require("child_process");

// --------------------------------------------------
// Paths and configuration
// --------------------------------------------------

const PROJECT_DIR = path.resolve(__dirname, "..");
const PUBLIC_DIR = path.join(__dirname, "public");
const HISTORY_DIR = path.join(PROJECT_DIR, "history");
const DEVICES_FILE = path.join(PROJECT_DIR, "devices.json");
const CONFIG_FILE = path.join(__dirname, "server_config.json");
const QUERY_SCRIPT = path.join(PROJECT_DIR, "QueryWave.py");
const PYTHON = path.join(PROJECT_DIR, ".venv", "bin", "python");

const DEFAULT_CONFIG = {
    port: 3000,
    history_interval_minutes: 60,
    history_hours: 3,
    device_connect_delay_seconds: 5
};

function load_config() {
    try {
        const saved_config = JSON.parse(fs.readFileSync(CONFIG_FILE, "utf8"));
        return { ...DEFAULT_CONFIG, ...saved_config };
    } catch {
        fs.writeFileSync(CONFIG_FILE, JSON.stringify(DEFAULT_CONFIG, null, 2));
        return { ...DEFAULT_CONFIG };
    }
}

let config = load_config();

// --------------------------------------------------
// Registry
// --------------------------------------------------

function load_devices() {
    try {
        const data = JSON.parse(fs.readFileSync(DEVICES_FILE, "utf8"));
        return Array.isArray(data.devices) ? data.devices : [];
    } catch (err) {
        console.error("Failed to load devices.json:", err.message);
        return [];
    }
}

function save_devices(devices) {
    const temporary_file = `${DEVICES_FILE}.tmp`;
    fs.writeFileSync(
        temporary_file,
        JSON.stringify({ devices }, null, 2) + "\n"
    );
    fs.renameSync(temporary_file, DEVICES_FILE);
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
        return fs.readFileSync(file_path, "utf8")
            .split(/\r?\n/)
            .filter(line => line.trim())
            .flatMap(line => {
                try {
                    return [JSON.parse(line)];
                } catch (err) {
                    console.warn("Skipping malformed JSONL record:", err.message);
                    return [];
                }
            });
    } catch {
        return [];
    }
}

function get_history_records(history) {
    if (!history || !Array.isArray(history.blocks)) return [];

    return history.blocks.flatMap(block =>
        Array.isArray(block.records) ? block.records : []
    );
}

function get_record_timestamp(record) {
    const timestamp = record.timestamp ?? record.block_timestamp;
    const number = Number(timestamp);

    return Number.isFinite(number) && number > 0 ? number : null;
}

function get_latest_record(records) {
    let latest_record = null;
    let latest_timestamp = -Infinity;

    for (const record of records) {
        const timestamp = get_record_timestamp(record);

        if (timestamp !== null && timestamp > latest_timestamp) {
            latest_timestamp = timestamp;
            latest_record = record;
        }
    }

    return latest_record;
}

function get_latest_acp(device) {
    const records = read_json_lines(
        path.join(HISTORY_DIR, acp_filename(device))
    );

    return records.length ? records[records.length - 1] : null;
}

// --------------------------------------------------
// Device data
// --------------------------------------------------

function get_device_data(device) {
    const history = read_json_file(
        path.join(HISTORY_DIR, history_filename(device))
    );

    return {
        device,
        history,
        records: get_history_records(history),
        acp: read_json_lines(
            path.join(HISTORY_DIR, acp_filename(device))
        )
    };
}

function get_device_summary(device) {
    const history = read_json_file(
        path.join(HISTORY_DIR, history_filename(device))
    );

    const records = get_history_records(history);

    return {
        device,
        enabled: is_device_enabled(device),
        history: {
            record_count: records.length,
            block_count: history?.blocks?.length ?? 0,
            last_fetched_at_utc:
                history?.retrieval?.last_fetched_at_utc ?? null
        },
        latest_record: get_latest_record(records),
        latest_acp: get_latest_acp(device)
    };
}

// --------------------------------------------------
// Comparison data
// --------------------------------------------------

const COMPARISON_METRICS = {
    temperature_c: {
        label: "Temperature",
        unit: "°C",
        decimals: 2,
        keys: ["temperature_c"]
    },
    humidity_pct: {
        label: "Humidity",
        unit: "%",
        decimals: 1,
        keys: ["humidity_pct"]
    },
    pressure_hpa: {
        label: "Pressure",
        unit: "hPa",
        decimals: 2,
        keys: ["pressure_hpa"]
    },
    voc: {
        label: "VOC",
        unit: "device-native units",
        decimals: 0,
        keys: ["voc", "voc_ppb"]
    },
    co2_ppm: {
        label: "CO₂",
        unit: "ppm",
        decimals: 0,
        keys: ["co2_ppm"]
    },
    radon_st: {
        label: "Radon short-term",
        unit: "Bq/m³",
        decimals: 0,
        keys: ["radon_st"]
    },
    radon_lt: {
        label: "Radon long-term",
        unit: "Bq/m³",
        decimals: 0,
        keys: ["radon_lt"]
    }
};

function get_comparison_data(serials, metric, hours) {
    const metric_info = COMPARISON_METRICS[metric];

    if (!metric_info) {
        throw new Error("Unsupported comparison measurement");
    }

    const devices = load_devices();
    const selected_devices = serials
        .map(serial => devices.find(device => device.serial === serial))
        .filter(Boolean);

    const cutoff = hours === null
        ? 0
        : Date.now() / 1000 - hours * 3600;

    return {
        metric,
        metric_info,
        series: selected_devices.map(device => {
            const history = read_json_file(
                path.join(HISTORY_DIR, history_filename(device))
            );

            const records = get_history_records(history);
            const source_key = metric_info.keys.find(key =>
                records.some(record =>
                    record[key] !== null &&
                    record[key] !== undefined &&
                    Number.isFinite(Number(record[key]))
                )
            );

            const points = source_key
                ? records.flatMap(record => {
                    const timestamp = get_record_timestamp(record);
                    const value = Number(record[source_key]);

                    if (
                        timestamp === null ||
                        timestamp < cutoff ||
                        !Number.isFinite(value)
                    ) {
                        return [];
                    }

                    return [{ x: timestamp * 1000, y: value }];
                }).sort((a, b) => a.x - b.x)
                : [];

            return {
                serial: device.serial,
                name: device.name || device.model,
                model: device.model,
                source_key: source_key || null,
                points
            };
        })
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
    const lines = String(output_text).split(/\r?\n/).filter(Boolean);
    job.output.push(...lines);

    if (job.output.length > 200) {
        job.output.splice(0, job.output.length - 200);
    }

    console.log(`[Job ${job.id}] ${String(output_text).trimEnd()}`);
}

function build_query_args(job) {
    const args = [];

    if (job.serial) args.push("--serial", job.serial);

    if (job.full) {
        args.push("--full");
    } else {
        args.push("--hours", String(job.hours));
    }

    return args;
}

function process_queue() {
    if (active_job || job_queue.length === 0) return;

    active_job = job_queue.shift();
    run_job(active_job);
}

function run_job(job) {
    job.status = "running";
    job.started_at = new Date().toISOString();

    const args = [QUERY_SCRIPT, ...build_query_args(job)];

    append_output(job, `Starting: ${PYTHON} ${args.join(" ")}`);

    const child = spawn(PYTHON, args, {
        cwd: PROJECT_DIR,
        env: process.env
    });

    job.pid = child.pid;

    child.stdout.on("data", data => append_output(job, data.toString()));
    child.stderr.on("data", data => append_output(job, data.toString()));

    child.on("error", err => {
        if (job.status !== "running") return;

        job.status = "failed";
        job.error = err.message;
        job.finished_at = new Date().toISOString();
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

function finish_job() {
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
    if (history_timer) clearInterval(history_timer);

    const interval_ms =
        Math.max(1, Number(config.history_interval_minutes) || 60) * 60000;

    next_history_run = Date.now() + interval_ms;

    history_timer = setInterval(() => {
        console.log("Scheduled history collection starting...");
        create_job("scheduled-history");
        next_history_run = Date.now() + interval_ms;
    }, interval_ms);
}

function start_scheduler() {
    schedule_history();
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

async function read_json_body(req) {
    const body = await read_request_body(req);
    return body ? JSON.parse(body) : {};
}

// --------------------------------------------------
// Status
// --------------------------------------------------

function get_status() {
    const devices = load_devices();

    return {
        uptime_seconds: Math.floor(process.uptime()),
        timestamp: new Date().toISOString(),
        config,
        devices: devices.length,
        enabled_devices: devices.filter(is_device_enabled).length,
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

async function handle_api(req, res, pathname, search_params) {
    let devices = load_devices();

    if (req.method === "GET" && pathname === "/api/devices") {
        return send_json(res, 200, devices);
    }

    if (req.method === "GET" && pathname === "/api/data") {
        return send_json(res, 200, devices.map(get_device_summary));
    }

    if (req.method === "GET" && pathname === "/api/status") {
        return send_json(res, 200, get_status());
    }

    if (req.method === "GET" && pathname === "/api/jobs") {
        return send_json(res, 200, {
            active: active_job,
            queued: job_queue,
            recent: job_history
        });
    }

    if (req.method === "GET" && pathname === "/api/config") {
        return send_json(res, 200, config);
    }

    if (req.method === "POST" && pathname === "/api/config") {
        try {
            const incoming = await read_json_body(req);
            const allowed = [
                "history_interval_minutes",
                "history_hours",
                "device_connect_delay_seconds"
            ];

            for (const key of allowed) {
                if (incoming[key] !== undefined) {
                    const value = Number(incoming[key]);
                    if (!Number.isFinite(value) || value < 0) {
                        throw new Error(`Invalid config value: ${key}`);
                    }
                    config[key] = value;
                }
            }

            fs.writeFileSync(CONFIG_FILE, JSON.stringify(config, null, 2));
            schedule_history();

            return send_json(res, 200, { success: true, config });
        } catch (err) {
            return send_json(res, 400, { success: false, error: err.message });
        }
    }

    // Device rename and enable/disable.
    const edit_match = pathname.match(/^\/api\/device\/([^/]+)$/);

    if (req.method === "PATCH" && edit_match) {
        try {
            const serial = decodeURIComponent(edit_match[1]);
            const body = await read_json_body(req);
            const index = devices.findIndex(device => device.serial === serial);

            if (index === -1) {
                return send_json(res, 404, { error: "Device not found" });
            }

            if (body.name !== undefined) {
                if (typeof body.name !== "string" || !body.name.trim()) {
                    throw new Error("Device name cannot be empty");
                }
                devices[index].name = body.name.trim().slice(0, 60);
            }

            if (body.enabled !== undefined) {
                if (typeof body.enabled !== "boolean") {
                    throw new Error("enabled must be true or false");
                }
                devices[index].enabled = body.enabled;
            }

            save_devices(devices);
            return send_json(res, 200, { success: true, device: devices[index] });
        } catch (err) {
            return send_json(res, 400, { success: false, error: err.message });
        }
    }

    // Compact comparison payload: only requested serials and measurement.
    if (req.method === "GET" && pathname === "/api/compare") {
        try {
            const serials = (search_params.get("serials") || "")
                .split(",")
                .map(value => value.trim())
                .filter(Boolean)
                .slice(0, 25);

            const metric = search_params.get("metric") || "temperature_c";
            const hours_value = search_params.get("hours") || "24";
            const hours = hours_value === "all" ? null : Number(hours_value);

            if (!serials.length) {
                throw new Error("Select at least one device");
            }

            if (hours !== null && (!Number.isFinite(hours) || hours <= 0)) {
                throw new Error("Invalid time range");
            }

            return send_json(
                res,
                200,
                get_comparison_data(serials, metric, hours)
            );
        } catch (err) {
            return send_json(res, 400, { error: err.message });
        }
    }

    if (req.method === "POST" && pathname === "/api/query") {
        return send_json(res, 202, create_job("manual-query"));
    }

    if (req.method === "POST" && pathname === "/api/query/full") {
        return send_json(
            res,
            202,
            create_job("manual-full-history", { full: true })
        );
    }

    const device_match = pathname.match(/^\/api\/device\/([^/]+)$/);

    if (req.method === "GET" && device_match) {
        const serial = decodeURIComponent(device_match[1]);
        const device = devices.find(item => item.serial === serial);

        if (!device) {
            return send_json(res, 404, { error: "Device not found" });
        }

        return send_json(res, 200, get_device_data(device));
    }

    const query_match = pathname.match(/^\/api\/query\/([^/]+)$/);

    if (req.method === "POST" && query_match) {
        const serial = decodeURIComponent(query_match[1]);
        const device = devices.find(item => item.serial === serial);

        if (!device) return send_json(res, 404, { error: "Device not found" });
        if (!is_device_enabled(device)) {
            return send_json(res, 409, { error: "Device is disabled" });
        }

        return send_json(
            res,
            202,
            create_job("manual-device-query", { serial })
        );
    }

    const full_match = pathname.match(/^\/api\/query\/full\/([^/]+)$/);

    if (req.method === "POST" && full_match) {
        const serial = decodeURIComponent(full_match[1]);
        const device = devices.find(item => item.serial === serial);

        if (!device) return send_json(res, 404, { error: "Device not found" });
        if (!is_device_enabled(device)) {
            return send_json(res, 409, { error: "Device is disabled" });
        }

        return send_json(
            res,
            202,
            create_job("manual-device-full-history", { serial, full: true })
        );
    }

    return send_json(res, 404, { error: "API endpoint not found" });
}

// --------------------------------------------------
// Static files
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
    let decoded_path;

    try {
        decoded_path = decodeURIComponent(pathname);
    } catch {
        res.writeHead(400);
        return res.end("Bad request");
    }

    const file_path = path.resolve(PUBLIC_DIR, `.${decoded_path}`);
    const relative_path = path.relative(PUBLIC_DIR, file_path);

    if (relative_path.startsWith("..") || path.isAbsolute(relative_path)) {
        res.writeHead(403);
        return res.end("Forbidden");
    }

    fs.readFile(file_path, (err, data) => {
        if (err) {
            res.writeHead(404);
            return res.end("Not found");
        }

        res.writeHead(200, {
            "Content-Type":
                MIME_TYPES[path.extname(file_path)] || "application/octet-stream"
        });
        res.end(data);
    });
}

// --------------------------------------------------
// Server
// --------------------------------------------------

const server = http.createServer(async (req, res) => {
    let url;

    try {
        url = new URL(req.url, `http://${req.headers.host || "localhost"}`);
    } catch {
        res.writeHead(400);
        return res.end("Bad request");
    }

    if (url.pathname.startsWith("/api/")) {
        try {
            await handle_api(req, res, url.pathname, url.searchParams);
        } catch (err) {
            console.error("API error:", err);
            if (!res.headersSent) {
                send_json(res, 500, { error: "Internal server error" });
            }
        }
        return;
    }

    serve_static(req, res, url.pathname);
});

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

function shutdown() {
    console.log("Shutting down dashboard server...");
    if (history_timer) clearInterval(history_timer);
    server.close(() => process.exit(0));
}

process.on("SIGINT", shutdown);
process.on("SIGTERM", shutdown);
