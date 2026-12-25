/* OptiScope DSS JSON Lines server. Mozilla Rhino ES5 only. */
importPackage(Packages.com.ti.debug.engine.scripting);
importPackage(Packages.com.ti.ccstudio.scripting.environment);

var PROTOCOL_VERSION = "1.0";
var reader = new java.io.BufferedReader(
    new java.io.InputStreamReader(java.lang.System["in"], "UTF-8")
);
var scriptEnv = null;
var debugServer = null;
var debugSession = null;
var connected = false;
var ccxmlPath = null;
var targetCpu = null;
var startedAt = java.lang.System.currentTimeMillis();

function isArray(value) {
    return Object.prototype.toString.call(value) === "[object Array]";
}

function quoteString(value) {
    var text = String(value);
    var out = "\"";
    var i;
    var code;
    var ch;
    for (i = 0; i < text.length; i += 1) {
        ch = text.charAt(i);
        code = text.charCodeAt(i);
        if (ch === "\"" || ch === "\\") {
            out += "\\" + ch;
        } else if (ch === "\b") {
            out += "\\b";
        } else if (ch === "\f") {
            out += "\\f";
        } else if (ch === "\n") {
            out += "\\n";
        } else if (ch === "\r") {
            out += "\\r";
        } else if (ch === "\t") {
            out += "\\t";
        } else if (code < 32) {
            out += "\\u" + ("000" + code.toString(16)).slice(-4);
        } else {
            out += ch;
        }
    }
    return out + "\"";
}

function stringify(value) {
    var parts;
    var i;
    var key;
    if (value === null) {
        return "null";
    }
    if (typeof value === "string") {
        return quoteString(value);
    }
    if (typeof value === "number") {
        return isFinite(value) ? String(value) : "null";
    }
    if (typeof value === "boolean") {
        return value ? "true" : "false";
    }
    if (isArray(value)) {
        parts = [];
        for (i = 0; i < value.length; i += 1) {
            parts.push(stringify(value[i]));
        }
        return "[" + parts.join(",") + "]";
    }
    if (typeof value === "object") {
        parts = [];
        for (key in value) {
            if (Object.prototype.hasOwnProperty.call(value, key) &&
                    typeof value[key] !== "undefined" && typeof value[key] !== "function") {
                parts.push(quoteString(key) + ":" + stringify(value[key]));
            }
        }
        return "{" + parts.join(",") + "}";
    }
    return "null";
}

/* Small, strict JSON parser used when Rhino does not provide JSON.parse. */
function parseJson(text) {
    var at = 0;
    function fail(message) {
        throw new Error(message + " at character " + at);
    }
    function white() {
        while (at < text.length && /\s/.test(text.charAt(at))) {
            at += 1;
        }
    }
    function stringValue() {
        var out = "";
        var ch;
        var hex;
        at += 1;
        while (at < text.length) {
            ch = text.charAt(at);
            at += 1;
            if (ch === "\"") {
                return out;
            }
            if (ch === "\\") {
                if (at >= text.length) {
                    fail("Unterminated escape");
                }
                ch = text.charAt(at);
                at += 1;
                if (ch === "u") {
                    hex = text.substr(at, 4);
                    if (!/^[0-9a-fA-F]{4}$/.test(hex)) {
                        fail("Invalid unicode escape");
                    }
                    out += String.fromCharCode(parseInt(hex, 16));
                    at += 4;
                } else if (ch === "b") {
                    out += "\b";
                } else if (ch === "f") {
                    out += "\f";
                } else if (ch === "n") {
                    out += "\n";
                } else if (ch === "r") {
                    out += "\r";
                } else if (ch === "t") {
                    out += "\t";
                } else if (ch === "\"" || ch === "\\" || ch === "/") {
                    out += ch;
                } else {
                    fail("Invalid escape");
                }
            } else {
                if (ch.charCodeAt(0) < 32) {
                    fail("Control character in string");
                }
                out += ch;
            }
        }
        fail("Unterminated string");
        return null;
    }
    function numberValue() {
        var rest = text.substring(at);
        var match = /^-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?/.exec(rest);
        var number;
        if (!match) {
            fail("Invalid number");
        }
        at += match[0].length;
        number = Number(match[0]);
        if (!isFinite(number)) {
            fail("Non-finite number");
        }
        return number;
    }
    function value() {
        var result;
        var key;
        white();
        if (at >= text.length) {
            fail("Unexpected end");
        }
        if (text.charAt(at) === "\"") {
            return stringValue();
        }
        if (text.charAt(at) === "{") {
            result = {};
            at += 1;
            white();
            if (text.charAt(at) === "}") {
                at += 1;
                return result;
            }
            while (true) {
                white();
                if (text.charAt(at) !== "\"") {
                    fail("Object key must be a string");
                }
                key = stringValue();
                white();
                if (text.charAt(at) !== ":") {
                    fail("Missing colon");
                }
                at += 1;
                result[key] = value();
                white();
                if (text.charAt(at) === "}") {
                    at += 1;
                    return result;
                }
                if (text.charAt(at) !== ",") {
                    fail("Missing comma");
                }
                at += 1;
            }
        }
        if (text.charAt(at) === "[") {
            result = [];
            at += 1;
            white();
            if (text.charAt(at) === "]") {
                at += 1;
                return result;
            }
            while (true) {
                result.push(value());
                white();
                if (text.charAt(at) === "]") {
                    at += 1;
                    return result;
                }
                if (text.charAt(at) !== ",") {
                    fail("Missing comma");
                }
                at += 1;
            }
        }
        if (text.substr(at, 4) === "true") {
            at += 4;
            return true;
        }
        if (text.substr(at, 5) === "false") {
            at += 5;
            return false;
        }
        if (text.substr(at, 4) === "null") {
            at += 4;
            return null;
        }
        return numberValue();
    }
    var parsed = value();
    white();
    if (at !== text.length) {
        fail("Trailing content");
    }
    return parsed;
}

function parseLine(line) {
    if (typeof JSON !== "undefined" && JSON && typeof JSON.parse === "function") {
        return JSON.parse(String(line));
    }
    return parseJson(String(line));
}

function emit(response) {
    java.lang.System.out.println(stringify(response));
    java.lang.System.out.flush();
}

function response(id, ok, data, error) {
    return {
        protocol_version: PROTOCOL_VERSION,
        id: id,
        ok: ok,
        data: data,
        error: error
    };
}

function errorObject(code, message, details) {
    return {code: code, message: message, details: details || {}};
}

function errorCodeFor(exception, defaultCode) {
    var message = String(exception);
    var lower = message.toLowerCase();
    if (lower.indexOf("symbol") >= 0 &&
            (lower.indexOf("not found") >= 0 || lower.indexOf("undefined") >= 0 ||
             lower.indexOf("unknown") >= 0)) {
        return "ERR_SYMBOL_NOT_FOUND";
    }
    if (lower.indexOf("type") >= 0 || lower.indexOf("convert") >= 0) {
        return "ERR_TYPE_MISMATCH";
    }
    return defaultCode;
}

function requireConnected() {
    if (!connected || debugSession === null) {
        throw {bridgeCode: "ERR_BRIDGE_NOT_CONNECTED", message: "Target is not connected"};
    }
}

function requireParams(params, expected) {
    var found = 0;
    var i;
    var key;
    for (key in params) {
        if (Object.prototype.hasOwnProperty.call(params, key)) {
            found += 1;
        }
    }
    if (found !== expected.length) {
        throw {bridgeCode: "ERR_BRIDGE_PROTOCOL_ERROR", message: "Unexpected params fields"};
    }
    for (i = 0; i < expected.length; i += 1) {
        if (!Object.prototype.hasOwnProperty.call(params, expected[i])) {
            throw {bridgeCode: "ERR_BRIDGE_PROTOCOL_ERROR", message: "Missing params field"};
        }
    }
}

function validSymbol(symbol) {
    return typeof symbol === "string" &&
        /^[A-Za-z_$][A-Za-z0-9_$]*(?:\.[A-Za-z_$][A-Za-z0-9_$]*)*$/.test(symbol);
}

function numericExpression(symbol) {
    var raw;
    var text;
    var number;
    var integerProbe;
    if (!validSymbol(symbol)) {
        throw {bridgeCode: "ERR_SYMBOL_NOT_FOUND", message: "Invalid symbol name"};
    }
    try {
        raw = debugSession.expression.evaluateToString(symbol);
        text = String(raw).replace(/^\s+|\s+$/g, "");
        number = Number(text);
    } catch (ex) {
        throw {
            bridgeCode: errorCodeFor(ex, "ERR_SYMBOL_NOT_FOUND"),
            message: String(ex)
        };
    }
    if (!isFinite(number)) {
        throw {bridgeCode: "ERR_TYPE_MISMATCH", message: "Symbol is not a finite number"};
    }
    try {
        /* Determine declared arithmetic semantics, not whether the value has decimals. */
        integerProbe = debugSession.expression.evaluate(
            "((" + symbol + ") / 2.0 != (" + symbol + ") / 2) || " +
            "((" + symbol + " + 1) / 2.0 != (" + symbol + " + 1) / 2)"
        );
    } catch (typeEx) {
        throw {bridgeCode: "ERR_TYPE_MISMATCH", message: String(typeEx)};
    }
    return {
        value: number,
        valueType: Number(integerProbe) !== 0 ? "int" : "float"
    };
}

function disconnectTarget() {
    if (debugSession !== null) {
        try {
            if (connected) {
                debugSession.target.disconnect();
            }
        } catch (ex) {
            java.lang.System.err.println("DSS disconnect diagnostic: " + String(ex));
        }
    }
    debugSession = null;
    connected = false;
}

function handle(command, params) {
    var value;
    var previous;
    var readback;
    var verify;
    var literal;
    var numeric;
    var sessionSelector;
    if (command === "ping") {
        requireParams(params, []);
        return {
            alive: true,
            engine: "TI DSS Rhino",
            dss_version: null
        };
    }
    if (command === "connect") {
        requireParams(params, ["ccxml_path", "target_cpu"]);
        if (!params || typeof params.ccxml_path !== "string" ||
                params.ccxml_path.length === 0) {
            throw {bridgeCode: "ERR_BRIDGE_CONNECT_FAILED", message: "ccxml_path is required"};
        }
        if (params.target_cpu !== null && typeof params.target_cpu !== "string") {
            throw {bridgeCode: "ERR_BRIDGE_PROTOCOL_ERROR", message: "Invalid target_cpu"};
        }
        disconnectTarget();
        try {
            scriptEnv = ScriptingEnvironment.instance();
            debugServer = scriptEnv.getServer("DebugServer.1");
            ccxmlPath = params.ccxml_path;
            targetCpu = (typeof params.target_cpu === "string" && params.target_cpu.length > 0) ?
                params.target_cpu : null;
            sessionSelector = targetCpu === null ? ".*" : targetCpu;
            debugServer.setConfig(ccxmlPath);
            debugSession = debugServer.openSession(sessionSelector);
            debugSession.target.connect();
            connected = true;
        } catch (ex) {
            disconnectTarget();
            throw {bridgeCode: "ERR_BRIDGE_CONNECT_FAILED", message: String(ex)};
        }
        return {connected: true, target_cpu: targetCpu, ccxml_path: ccxmlPath,
            engine_version: null};
    }
    if (command === "status") {
        requireParams(params, []);
        return {connected: connected, mode: "dss", target_cpu: targetCpu, ccxml_path: ccxmlPath,
            engine_version: null,
            uptime_ms: Number(java.lang.System.currentTimeMillis() - startedAt)};
    }
    if (command === "read") {
        requireParams(params, ["symbol"]);
        requireConnected();
        numeric = numericExpression(params.symbol);
        return {symbol: params.symbol, value: numeric.value,
            value_type: numeric.valueType};
    }
    if (command === "write") {
        requireParams(params, ["symbol", "value", "verify_readback"]);
        requireConnected();
        if (!params || !validSymbol(params.symbol)) {
            throw {bridgeCode: "ERR_SYMBOL_NOT_FOUND", message: "Invalid symbol name"};
        }
        if (typeof params.value !== "number" || !isFinite(params.value)) {
            throw {bridgeCode: "ERR_TYPE_MISMATCH", message: "Write value must be finite"};
        }
        if (typeof params.verify_readback !== "boolean") {
            throw {bridgeCode: "ERR_TYPE_MISMATCH", message: "verify_readback must be boolean"};
        }
        numeric = numericExpression(params.symbol);
        if (numeric.valueType === "int" && Math.floor(params.value) !== params.value) {
            throw {
                bridgeCode: "ERR_TYPE_MISMATCH",
                message: "Integer target symbol requires an integer value"
            };
        }
        previous = numeric.value;
        literal = String(params.value);
        try {
            debugSession.expression.evaluate("(" + params.symbol + " = " + literal + ")");
        } catch (ex) {
            throw {bridgeCode: errorCodeFor(ex, "ERR_TYPE_MISMATCH"), message: String(ex)};
        }
        verify = params.verify_readback !== false;
        readback = verify ? numericExpression(params.symbol).value : null;
        return {symbol: params.symbol, previous_value: previous, written_value: params.value,
            readback_value: readback, verified: verify && readback === params.value};
    }
    if (command === "disconnect") {
        requireParams(params, []);
        disconnectTarget();
        return {connected: false};
    }
    if (command === "shutdown") {
        requireParams(params, []);
        disconnectTarget();
        return {shutdown: true};
    }
    throw {bridgeCode: "ERR_BRIDGE_PROTOCOL_ERROR", message: "Unknown command"};
}

function mainLoop() {
    var line;
    var request;
    var id;
    var data;
    var code;
    while ((line = reader.readLine()) !== null) {
        request = null;
        id = null;
        try {
            request = parseLine(line);
            if (request && typeof request.id === "string") {
                id = request.id;
            }
            if (!request || typeof request !== "object" || isArray(request)) {
                throw {bridgeCode: "ERR_BRIDGE_PROTOCOL_ERROR", message: "Malformed request frame"};
            }
            requireParams(request, ["protocol_version", "id", "cmd", "params"]);
            if (request.protocol_version !== PROTOCOL_VERSION ||
                    typeof request.id !== "string" || typeof request.cmd !== "string" ||
                    !request.params || typeof request.params !== "object" ||
                    isArray(request.params)) {
                throw {bridgeCode: "ERR_BRIDGE_PROTOCOL_ERROR", message: "Malformed request frame"};
            }
            data = handle(request.cmd, request.params);
            emit(response(id, true, data, null));
            if (request.cmd === "shutdown") {
                return;
            }
        } catch (ex) {
            code = ex && ex.bridgeCode ? ex.bridgeCode : "ERR_BRIDGE_PROTOCOL_ERROR";
            emit(response(id, false, null, errorObject(code,
                ex && ex.message ? String(ex.message) : String(ex), {})));
        }
    }
    disconnectTarget();
}

mainLoop();
