import Toybox.Application;
import Toybox.Communications;
import Toybox.Lang;
import Toybox.Math;
import Toybox.System;
import Toybox.Time;
import Toybox.Timer;
import Toybox.WatchUi;

// Every callback owns an immutable generation, not a mutable global request ID.
class BridgeReply {
    var engine;
    var generation;
    var operation;
    function initialize(owner, epoch, op) {
        engine = owner;
        generation = epoch;
        operation = op;
    }
    function receive(code as Lang.Number, data as Lang.Dictionary or Lang.String or Null) as Void {
        engine.receive(generation, operation, code, data);
    }
}

class SyncEngine {
    var config = null;
    var queue = null;
    var cache = null;
    var generation = 0;
    var flight = false;
    var foreground = false;
    var blockedSetup = false;
    var storageBroken = false;
    var fresh = false;
    var failures = 0;
    var due = 0;
    var timer = null;
    var message = "Set up in app settings";
    var selected = 0;
    var selectedUid = null;

    function initialize() {}
    function now() { return Time.now().value(); }
    function read(key) { return Application.Storage.getValue(key); }
    function write(key, value) { Application.Storage.setValue(key, value); }

    function save(key, value) {
        try {
            write(key, value);
            return true;
        } catch (e) {
            storageBroken = true;
            message = "Storage error. Queue kept. Restart app.";
            WatchUi.requestUpdate();
            return false;
        }
    }

    function text(value, limit) {
        return value instanceof Lang.String && value.length() > 0 && value.length() <= limit;
    }

    function validOrigin(url) {
        if (!text(url, 512) || url.length() < 9 || !url.substring(0, 8).equals("https://")) { return false; }
        var host = url.substring(8, url.length());
        if (host.length() == 0) { return false; }
        for (var i = 0; i < host.length(); i++) {
            var c = host.substring(i, i + 1);
            if ("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-:[]".find(c) == null) { return false; }
        }
        var port = null;
        if (host.substring(0, 1).equals("[")) {
            var close = host.find("]");
            if (close == null || close < 3 || host.find(":") == null) { return false; }
            var address = host.substring(1, close);
            for (var j = 0; j < address.length(); j++) {
                if ("0123456789abcdefABCDEF:.".find(address.substring(j, j+1)) == null) { return false; }
            }
            if (close + 1 < host.length()) {
                if (!host.substring(close+1, close+2).equals(":")) { return false; }
                port = host.substring(close+2, host.length());
            }
        } else {
            var colon = host.find(":");
            if (colon != null) { port = host.substring(colon+1, host.length()); host = host.substring(0, colon); }
            if (host.length() == 0) { return false; }
            for (var k = 0; k < host.length(); k++) {
                if ("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-".find(host.substring(k, k+1)) == null) { return false; }
            }
        }
        if (port != null) {
            if (port.length() == 0 || port.length() > 5) { return false; }
            for (var p = 0; p < port.length(); p++) { if ("0123456789".find(port.substring(p, p+1)) == null) { return false; } }
            if (port.toNumber() < 1 || port.toNumber() > 65535) { return false; }
        }
        return true;
    }

    function identity(a, b) {
        return a != null && b != null && a["url"].equals(b["url"]) && a["bindingId"].equals(b["bindingId"]);
    }

    function load() {
        try {
            config = read("credentials.v1");
            queue = read("queue.v1");
            cache = read("cache.v1");
            if (config != null && (!(config instanceof Lang.Dictionary) || !validOrigin(config["url"]) ||
                !text(config["bindingId"], 256) || !text(config["keyId"], 256) || !text(config["secret"], 1024))) { throw new Lang.InvalidValueException("credentials"); }
            if (queue != null) {
                if (!(queue instanceof Lang.Dictionary) || queue["version"] != 1 ||
                    !(queue["ops"] instanceof Lang.Array) || queue["ops"].size() > 100 ||
                    (queue["halt"] != null && !text(queue["halt"], 256))) { throw new Lang.InvalidValueException("queue"); }
                if (!identity(queue, config)) {
                    // A crash between saving new credentials and replacing an EMPTY queue is safe.
                    if (queue["ops"].size() != 0 || config == null) { throw new Lang.InvalidValueException("queue identity"); }
                    queue = emptyQueue(config);
                }
                var ids = {};
                var uids = {};
                for (var i = 0; i < queue["ops"].size(); i++) {
                    var op = queue["ops"][i];
                    if (!(op instanceof Lang.Dictionary) || !text(op["uid"], 256) || !text(op["operation_id"], 160) ||
                        !(op["createdAt"] instanceof Lang.Number) || !(op["attempted"] instanceof Lang.Boolean) ||
                        !(op["approvedAt"] instanceof Lang.Number) || ids.hasKey(op["operation_id"]) || uids.hasKey(op["uid"])) { throw new Lang.InvalidValueException("operation"); }
                    ids[op["operation_id"]] = true;
                    uids[op["uid"]] = true;
                }
            }
            if (cache != null && (!(cache instanceof Lang.Dictionary) || !identity(cache, config) ||
                !(cache["readAt"] instanceof Lang.Number) || !validList(cache["data"]))) { cache = null; }
            if (queue == null && config != null) { queue = emptyQueue(config); }
        } catch (e) {
            storageBroken = true;
            queue = null;
            cache = null;
            config = null;
            message = "Stored data invalid. No requests sent.";
        }
    }

    function emptyQueue(target) {
        return {"version" => 1, "url" => target["url"], "bindingId" => target["bindingId"], "ops" => [], "halt" => null};
    }

    function invalidate() {
        generation += 1;
        Communications.cancelAllRequests();
        flight = false;
        fresh = false;
    }

    function configure() {
        if (storageBroken) { return; }
        invalidate();
        try {
            var url = Application.Properties.getValue("baseUrl");
            if (url instanceof Lang.String && url.length() > 8 && url.substring(url.length()-1, url.length()).equals("/")) { url = url.substring(0, url.length()-1); }
            var candidate = {"url" => url, "bindingId" => Application.Properties.getValue("bindingId"),
                "keyId" => Application.Properties.getValue("keyId"), "secret" => Application.Properties.getValue("watchKey")};
            blockedSetup = false;
            if (pendingCount() > 0 && (!identity(config, candidate) || !config["keyId"].equals(candidate["keyId"]))) {
                blockedSetup = true;
                message = "Setup changed. Restore it or discard queue in menu.";
                return;
            }
            if (!validOrigin(url) || !text(candidate["bindingId"], 256) || !headerText(candidate["keyId"], 256)) {
                blockedSetup = true;
                message = "Settings need HTTPS origin, key ID and binding ID";
                return;
            }
            if (candidate["secret"] == null || candidate["secret"].equals("")) {
                // Never borrow a stored secret for a different endpoint, binding or key ID.
                if (identity(config, candidate) && config["keyId"].equals(candidate["keyId"])) { candidate["secret"] = config["secret"]; }
            }
            if (!headerText(candidate["secret"], 1024)) {
                blockedSetup = true;
                message = "Enter the scoped watch secret in settings";
                return;
            }
            var changed = config == null || !identity(config, candidate) || !config["keyId"].equals(candidate["keyId"]) || !config["secret"].equals(candidate["secret"]);
            if (!save("credentials.v1", candidate)) { return; }
            config = candidate;
            // Only clear the provisioning property after Storage accepted the credential.
            Application.Properties.setValue("watchKey", "");
            if (queue == null || !identity(queue, config)) {
                var next = emptyQueue(config);
                if (!save("queue.v1", next)) { return; }
                queue = next;
                cache = null;
            }
            if (cache != null && !identity(cache, config)) { cache = null; }
            if (changed && queue["halt"] != null) {
                var resumed = queueCopy(queue["ops"], null);
                if (!save("queue.v1", resumed)) { return; }
                queue = resumed;
            }
            failures = 0;
            due = 0;
            message = queue["halt"] == null ? "Ready to sync" : queue["halt"];
            tick();
        } catch (e) {
            blockedSetup = true;
            message = "Unable to save settings. Check app settings.";
        }
    }

    function headerText(value, limit) {
        if (!text(value, limit)) { return false; }
        for (var i = 0; i < value.length(); i++) {
            var ch = value.substring(i, i+1).toCharArray()[0].toNumber();
            if (ch <= 32 || ch >= 127) { return false; }
        }
        return true;
    }

    function start() {
        foreground = true;
        if (timer == null) {
            timer = new Timer.Timer();
            timer.start(method(:tick), 1000, true);
        }
        // Returning from a menu may refresh the list, but must respect backoff.
        if (failures == 0) { due = 0; }
        fresh = false;
        tick();
    }

    function stop() {
        foreground = false;
        if (timer != null) { timer.stop(); timer = null; }
        invalidate();
    }

    function pendingCount() { return queue == null ? 0 : queue["ops"].size(); }
    function pending(uid) {
        if (queue != null) {
            for (var i = 0; i < queue["ops"].size(); i++) { if (queue["ops"][i]["uid"].equals(uid)) { return true; } }
        }
        return false;
    }
    function old(op) {
        var stamp = op["approvedAt"] > 0 ? op["approvedAt"] : op["createdAt"];
        return now() < stamp || now() - stamp >= 86400;
    }
    function hasOld() {
        if (queue != null) { for (var i = 0; i < queue["ops"].size(); i++) { if (old(queue["ops"][i])) { return true; } } }
        return false;
    }
    function queueCopy(ops, halt) {
        return {"version" => 1, "url" => queue["url"], "bindingId" => queue["bindingId"], "ops" => ops, "halt" => halt};
    }

    function nextId() {
        var sequence = read("sequence.v1");
        if (sequence == null) {
            sequence = {"prefix" => now().toString() + "-" + Math.rand().toString() + "-" + Math.rand().toString(), "counter" => 0};
        }
        if (!(sequence instanceof Lang.Dictionary) || !text(sequence["prefix"], 100) ||
            !(sequence["counter"] instanceof Lang.Number) || sequence["counter"] < 0 || sequence["counter"] >= 2147483646) {
            storageBroken = true;
            message = "Operation ID storage invalid. No changes sent.";
            return null;
        }
        var next = {"prefix" => sequence["prefix"], "counter" => sequence["counter"] + 1};
        if (!save("sequence.v1", next)) { return null; }
        return next["prefix"] + "-" + (next["counter"] as Lang.Number).toString();
    }

    function complete(uid) {
        if (storageBroken || blockedSetup || config == null || pending(uid) || pendingCount() >= 100) { return; }
        try {
            var id = nextId();
            if (id == null) { return; }
            var ops = queue["ops"].slice(0, queue["ops"].size());
            ops.add({"uid" => uid, "operation_id" => id, "createdAt" => now(), "attempted" => false, "approvedAt" => 0});
            var next = queueCopy(ops, queue["halt"]);
            if (!save("queue.v1", next)) { return; }
            queue = next;
            message = "Saved locally; pending sync";
            // A new local intent always gets a complete read before its first POST.
            fresh = false;
            if (failures == 0) { due = 0; }
            tick();
            WatchUi.requestUpdate();
        } catch (e) {
            storageBroken = true;
            message = "Cannot save operation. Nothing checked off.";
        }
    }

    function confirmOld() {
        if (storageBroken || queue == null || blockedSetup) { return; }
        var ops = [];
        for (var i = 0; i < queue["ops"].size(); i++) {
            var op = queue["ops"][i];
            ops.add({"uid" => op["uid"], "operation_id" => op["operation_id"], "createdAt" => op["createdAt"],
                "attempted" => op["attempted"], "approvedAt" => old(op) ? now() : op["approvedAt"]});
        }
        var next = queueCopy(ops, queue["halt"]);
        if (!save("queue.v1", next)) { return; }
        queue = next;
        fresh = false;
        due = 0;
        tick();
    }

    function discard() {
        if (storageBroken || config == null) { return; }
        invalidate();
        var next = emptyQueue(config);
        if (!save("queue.v1", next)) { return; }
        queue = next;
        configure();
    }

    function refresh() {
        // Auth/permanent failures require changed settings or explicit retry, never timer retry.
        if (storageBroken || blockedSetup || config == null) { return; }
        if (queue["halt"] != null) {
            var next = queueCopy(queue["ops"], null);
            if (!save("queue.v1", next)) { return; }
            queue = next;
        }
        failures = 0;
        fresh = false;
        due = 0;
        tick();
    }

    function tick() as Void {
        if (!foreground || flight || config == null || blockedSetup || storageBroken || queue["halt"] != null || now() < due) { return; }
        if (!fresh) { issue(null); return; }
        if (pendingCount() > 0) {
            if (hasOld()) {
                message = "Old pending work. Confirm in menu.";
                due = now() + 20;
                fresh = false;
                WatchUi.requestUpdate();
                return;
            }
            var op = queue["ops"][0];
            // Persist attempted BEFORE sending. A crash or lost reply must retrieve the receipt.
            var marked = {"uid" => op["uid"], "operation_id" => op["operation_id"], "createdAt" => op["createdAt"],
                "attempted" => true, "approvedAt" => op["approvedAt"]};
            var ops = queue["ops"].slice(0, queue["ops"].size());
            ops[0] = marked;
            var next = queueCopy(ops, null);
            if (!save("queue.v1", next)) { return; }
            queue = next;
            issue(marked);
            return;
        }
        fresh = false;
        due = now() + 20;
    }

    function issue(op) {
        flight = true;
        message = op == null ? "Reading full list..." : "Sending completion...";
        var headers = {"X-Garmin-Key-Id" => config["keyId"], "X-Garmin-Key" => config["secret"], "Accept" => "application/json"};
        var options = {:method => Communications.HTTP_REQUEST_METHOD_GET, :headers => headers,
            :responseType => Communications.HTTP_RESPONSE_CONTENT_TYPE_JSON};
        var params = null;
        var path = "/items";
        if (op != null) {
            path = "/complete";
            options[:method] = Communications.HTTP_REQUEST_METHOD_POST;
            headers["Content-Type"] = Communications.REQUEST_CONTENT_TYPE_JSON;
            params = {"binding_id" => config["bindingId"], "uid" => op["uid"], "operation_id" => op["operation_id"]};
        }
        var reply = new BridgeReply(self, generation, op);
        try {
            Communications.makeWebRequest(config["url"] + "/api/garmin_shopping_list_bridge/v1" + path, params, options, reply.method(:receive));
        } catch (e) {
            receive(generation, op, -1, null);
        }
        WatchUi.requestUpdate();
    }

    function validList(data) {
        if (!(data instanceof Lang.Dictionary) || data["api_version"] != 1 || !text(data["binding_id"], 256) ||
            !(data["title"] instanceof Lang.String) || data["title"].length() > 256 || !(data["items"] instanceof Lang.Array) || data["items"].size() > 100) { return false; }
        var seen = {};
        // The baseline JSON callback exposes no raw body length. Bound the compact representation;
        // the server must also enforce its 20 KB wire limit (including whitespace/escapes).
        var budget = 70 + jsonStringSize(data["title"]) + jsonStringSize(data["binding_id"]);
        for (var i = 0; i < data["items"].size(); i++) {
            var item = data["items"][i];
            if (!(item instanceof Lang.Dictionary) || !text(item["uid"], 256) || !(item["summary"] instanceof Lang.String) || item["summary"].length() > 2048 ||
                (!(item["status"] instanceof Lang.String)) || (!item["status"].equals("needs_action") && !item["status"].equals("completed")) || seen.hasKey(item["uid"])) { return false; }
            seen[item["uid"]] = true;
            budget += 44 + jsonStringSize(item["uid"]) + jsonStringSize(item["summary"]) + jsonStringSize(item["status"]);
        }
        return budget <= 20480;
    }

    function jsonStringSize(value) {
        var bytes = value.toUtf8Array();
        var size = 2 + bytes.size();
        for (var i = 0; i < bytes.size(); i++) {
            var b = bytes[i];
            if (b == 34 || b == 92) { size += 1; }
            else if (b < 32) { size += 5; }
        }
        return size;
    }

    function removeFirst() {
        var next = queueCopy(queue["ops"].slice(1, queue["ops"].size()), null);
        if (!save("queue.v1", next)) { return false; }
        queue = next;
        return true;
    }

    function reconcile() {
        var ops = [];
        var removed = false;
        for (var i = 0; i < queue["ops"].size(); i++) {
            var op = queue["ops"][i];
            var item = null;
            for (var j = 0; j < cache["data"]["items"].size(); j++) {
                var candidate = cache["data"]["items"][j];
                if (candidate["uid"].equals(op["uid"])) { item = candidate; break; }
            }
            // Attempted operations MUST reach the receipt lookup even if absent/completed now.
            // This preserves a receipt if the item was reopened after an earlier successful POST.
            if (!op["attempted"] && (item == null || item["status"].equals("completed")) && !old(op)) { removed = true; }
            else { ops.add(op); }
        }
        if (removed) {
            var next = queueCopy(ops, null);
            if (!save("queue.v1", next)) { return false; }
            queue = next;
            message = "Pending items already completed or removed";
        }
        return true;
    }

    function halt(reason) {
        message = reason;
        var next = queueCopy(queue["ops"], reason);
        if (save("queue.v1", next)) { queue = next; }
    }

    function receive(epoch, op, code, data) {
        if (epoch != generation || !foreground) { return; }
        flight = false;
        fresh = false;
        if (code == 200) {
            if (op == null) {
                if (!validList(data)) { halt("Invalid or oversized list. Check server; retry in menu."); }
                else if (!data["binding_id"].equals(config["bindingId"])) { halt("Binding mismatch. Check settings."); }
                else {
                    var next = {"url" => config["url"], "bindingId" => config["bindingId"], "readAt" => now(), "data" => data};
                    if (save("cache.v1", next)) {
                        cache = next;
                        fresh = true;
                        if (pendingCount() == 0) { failures = 0; }
                        message = "Synced";
                        if (reconcile()) { due = 0; tick(); }
                    }
                }
            } else if (data instanceof Lang.Dictionary && data["operation_id"] instanceof Lang.String &&
                data["operation_id"].equals(op["operation_id"]) && data["uid"] instanceof Lang.String && data["uid"].equals(op["uid"]) &&
                data["result"] instanceof Lang.String && data["result"].equals("completed") && data["replayed"] instanceof Lang.Boolean) {
                if (removeFirst()) { failures = 0; due = 0; message = "Receipt saved; refreshing"; tick(); }
            } else { halt("Invalid completion receipt. Queue kept; retry in menu."); }
        } else if (code == 404 && op != null && data instanceof Lang.Dictionary &&
            data["error"] instanceof Lang.String && data["error"].equals("item_not_found")) {
            // Authenticated missing-item response after receipt lookup: never create a replacement.
            if (removeFirst()) { message = "Item removed on server"; due = 0; tick(); }
        } else if (code == 401 || code == 403) { halt("Access denied. Update watch key in settings."); }
        else if (code == 400) { halt("Server rejected request (400). Queue kept."); }
        else if (code == 409) { halt("Binding or operation conflict (409). Queue kept."); }
        else if (code == 413 || code == -402 || code == -403) { halt("List too large. Reduce server list; retry in menu."); }
        else if (code == 507) { halt("Server receipt storage full (507). Contact admin."); }
        else if (code > 0 && code < 500 && code != 408 && code != 429) { halt("HTTP " + code.toString() + ". Check server; retry in menu."); }
        else {
            var delays = [5, 15, 30, 60];
            var index = failures < 4 ? failures : 3;
            due = now() + delays[index];
            failures += 1;
            message = "Offline/error " + code.toString() + "; retry in " + delays[index].toString() + "s";
        }
        WatchUi.requestUpdate();
    }

    function selectedItem() {
        // The cache may change between painting a row and handling its button press.
        var items = visibleItems();
        for (var i = 0; i < items.size(); i++) {
            var item = items[i];
            if (item["uid"].equals(selectedUid)) { return item; }
        }
        return null;
    }

    function visibleItems() {
        var result = [];
        if (cache != null) {
            for (var i = 0; i < cache["data"]["items"].size(); i++) {
                var item = cache["data"]["items"][i];
                if (item["status"].equals("needs_action") || pending(item["uid"])) { result.add(item); }
            }
        }
        return result;
    }
}
