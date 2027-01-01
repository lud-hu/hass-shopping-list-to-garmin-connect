import Toybox.Lang;
import Toybox.Test;

// In-memory persistence and captured requests exercise the production state machine.
class TestSyncEngine extends SyncEngine {
    var values = {};
    var requests = [];
    var clock = 200000;
    var rejectWrites = false;
    function initialize() {
        SyncEngine.initialize();
        config = {"url" => "https://example.test", "bindingId" => "list", "keyId" => "id", "secret" => "test-only"};
        queue = emptyQueue(config);
        foreground = true;
    }
    function now() { return clock; }
    function read(key) { return values[key]; }
    function write(key, value) {
        if (rejectWrites) { throw new Lang.InvalidValueException("simulated full storage"); }
        values[key] = value;
    }
    function issue(op) { flight = true; requests.add(op); }
    function list(status) {
        return {"api_version" => 1, "binding_id" => "list", "title" => "Groceries",
            "items" => [{"uid" => "milk", "summary" => "Milk", "status" => status}]};
    }
    function intent(attempted) {
        return {"uid" => "milk", "operation_id" => "install-1", "createdAt" => clock,
            "attempted" => attempted, "approvedAt" => 0};
    }
}

(:test)
function durableBeforeCheckbox(logger) {
    var engine = new TestSyncEngine();
    engine.rejectWrites = true;
    engine.complete("milk");
    Test.assertEqual(engine.pendingCount(), 0);
    Test.assertEqual(engine.requests.size(), 0);
    Test.assert(engine.storageBroken);
    return true;
}

(:test)
function fullReadBeforeReplay(logger) {
    var engine = new TestSyncEngine();
    engine.complete("milk");
    Test.assertEqual(engine.requests.size(), 1);
    Test.assert(engine.requests[0] == null);
    Test.assertEqual(engine.values["queue.v1"]["ops"].size(), 1);
    engine.receive(engine.generation, null, 200, engine.list("needs_action"));
    Test.assertEqual(engine.requests.size(), 2);
    Test.assert(engine.values["queue.v1"]["ops"][0]["attempted"]);
    Test.assertEqual(engine.requests[1]["uid"], "milk");
    return true;
}

(:test)
function receiptForAttemptedCompletedItem(logger) {
    var engine = new TestSyncEngine();
    var op = engine.intent(true);
    engine.queue["ops"].add(op);
    engine.receive(engine.generation, null, 200, engine.list("completed"));
    Test.assertEqual(engine.pendingCount(), 1);
    Test.assertEqual(engine.requests[0]["operation_id"], "install-1");
    engine.receive(engine.generation, op, 200, {"operation_id" => "install-1", "uid" => "milk", "result" => "completed", "replayed" => true});
    Test.assertEqual(engine.values["queue.v1"]["ops"].size(), 0);
    Test.assert(engine.requests[1] == null);
    return true;
}

(:test)
function neverSentCompletedIsReconciled(logger) {
    var engine = new TestSyncEngine();
    engine.queue["ops"].add(engine.intent(false));
    engine.receive(engine.generation, null, 200, engine.list("completed"));
    Test.assertEqual(engine.pendingCount(), 0);
    Test.assertEqual(engine.values["queue.v1"]["ops"].size(), 0);
    Test.assertEqual(engine.requests.size(), 0);
    return true;
}

(:test)
function openOnlyEmptyDropsUnsent(logger) {
    var engine = new TestSyncEngine();
    engine.queue["ops"].add(engine.intent(false));
    var data = engine.list("needs_action");
    data["items"] = [];
    engine.receive(engine.generation, null, 200, data);
    Test.assertEqual(engine.pendingCount(), 0);
    Test.assertEqual(engine.values["queue.v1"]["ops"].size(), 0);
    Test.assertEqual(engine.visibleItems().size(), 0);
    Test.assertEqual(engine.requests.size(), 0);
    return true;
}

(:test)
function openOnlyAbsentRetrievesReceipt(logger) {
    var engine = new TestSyncEngine();
    var op = engine.intent(true);
    engine.queue["ops"].add(op);
    engine.tick();
    Test.assert(engine.requests[0] == null);
    var data = engine.list("needs_action");
    data["items"] = [];
    engine.receive(engine.generation, null, 200, data);
    Test.assertEqual(engine.pendingCount(), 1);
    Test.assertEqual(engine.requests[1]["operation_id"], "install-1");
    Test.assertEqual(engine.requests[1]["uid"], "milk");
    engine.receive(engine.generation, engine.requests[1], 200,
        {"operation_id" => "install-1", "uid" => "milk", "result" => "completed", "replayed" => true});
    Test.assertEqual(engine.values["queue.v1"]["ops"].size(), 0);
    Test.assertEqual(engine.requests.size(), 3);
    Test.assert(engine.requests[2] == null);
    engine.receive(engine.generation, null, 200, data);
    Test.assertEqual(engine.visibleItems().size(), 0);
    return true;
}

(:test)
function lostReplyReopenedRetrievesReceipt(logger) {
    var engine = new TestSyncEngine();
    engine.complete("milk");
    engine.receive(engine.generation, null, 200, engine.list("needs_action"));
    var op = engine.requests[1];
    Test.assert(engine.values["queue.v1"]["ops"][0]["attempted"]);
    engine.receive(engine.generation, op, -1, null);
    engine.clock += 5;
    engine.tick();
    Test.assertEqual(engine.requests.size(), 3);
    Test.assert(engine.requests[2] == null);
    engine.receive(engine.generation, null, 200, engine.list("needs_action"));
    Test.assertEqual(engine.requests[3]["operation_id"], op["operation_id"]);
    Test.assertEqual(engine.requests[3]["uid"], "milk");
    engine.receive(engine.generation, engine.requests[3], 200,
        {"operation_id" => op["operation_id"], "uid" => "milk", "result" => "completed", "replayed" => true});
    Test.assertEqual(engine.values["queue.v1"]["ops"].size(), 0);
    Test.assertEqual(engine.requests.size(), 5);
    Test.assert(engine.requests[4] == null);
    engine.receive(engine.generation, null, 200, engine.list("needs_action"));
    Test.assertEqual(engine.visibleItems().size(), 1);
    Test.assert(!engine.pending("milk"));
    Test.assertEqual(engine.requests.size(), 5);
    return true;
}

(:test)
function openItemLimit(logger) {
    var engine = new TestSyncEngine();
    var data = engine.list("needs_action");
    data["items"] = [];
    for (var i = 0; i < 100; i++) {
        data["items"].add({"uid" => "item-" + i.toString(), "summary" => "Milk", "status" => "needs_action"});
    }
    Test.assert(engine.validList(data));
    engine.receive(engine.generation, null, 200, data);
    Test.assertEqual(engine.visibleItems().size(), 100);
    Test.assert(engine.queue["halt"] == null);
    data["items"].add({"uid" => "item-100", "summary" => "Milk", "status" => "needs_action"});
    Test.assert(!engine.validList(data));
    engine.receive(engine.generation, null, 200, data);
    Test.assert(engine.queue["halt"] != null);
    Test.assertEqual(engine.requests.size(), 0);
    return true;
}

(:test)
function oldWorkNeedsApproval(logger) {
    var engine = new TestSyncEngine();
    var op = engine.intent(true);
    op["createdAt"] = engine.clock - 86400;
    engine.queue["ops"].add(op);
    engine.receive(engine.generation, null, 200, engine.list("needs_action"));
    Test.assertEqual(engine.requests.size(), 0);
    Test.assertEqual(engine.pendingCount(), 1);
    engine.confirmOld();
    Test.assert(engine.requests[0] == null);
    engine.receive(engine.generation, null, 200, engine.list("needs_action"));
    Test.assertEqual(engine.requests[1]["operation_id"], "install-1");
    return true;
}

(:test)
function mixedAgeApproval(logger) {
    var engine = new TestSyncEngine();
    var expired = engine.intent(true);
    expired["createdAt"] -= 86400;
    var recent = engine.intent(false);
    recent["uid"] = "eggs";
    recent["operation_id"] = "install-2";
    recent["createdAt"] -= 86399;
    engine.queue["ops"] = [expired, recent];
    engine.confirmOld();
    var saved = engine.values["queue.v1"]["ops"];
    Test.assertEqual(saved[0]["approvedAt"], engine.clock);
    Test.assertEqual(saved[1]["approvedAt"], 0);
    engine.clock += 1;
    Test.assert(engine.hasOld());
    return true;
}

(:test)
function authStopAndGenerationGuard(logger) {
    var engine = new TestSyncEngine();
    engine.queue["ops"].add(engine.intent(true));
    engine.receive(engine.generation-1, null, 200, engine.list("needs_action"));
    Test.assert(engine.cache == null);
    engine.receive(engine.generation, null, 401, null);
    Test.assert(engine.values["queue.v1"]["halt"] != null);
    engine.clock += 100;
    engine.tick();
    Test.assertEqual(engine.requests.size(), 0);
    Test.assertEqual(engine.pendingCount(), 1);
    return true;
}

(:test)
function resumeRespectsBackoff(logger) {
    var engine = new TestSyncEngine();
    engine.receive(engine.generation, null, 503, null);
    engine.stop();
    engine.clock += 4;
    engine.start();
    var early = engine.requests.size();
    engine.clock += 1;
    engine.tick();
    engine.stop();
    Test.assertEqual(early, 0);
    Test.assertEqual(engine.requests.size(), 1);
    Test.assert(engine.requests[0] == null);
    return true;
}

(:test)
function postBackoffSurvivesSuccessfulReads(logger) {
    var engine = new TestSyncEngine();
    var op = engine.intent(true);
    engine.queue["ops"].add(op);
    engine.receive(engine.generation, op, 503, null);
    Test.assertEqual(engine.due, engine.clock + 5);
    engine.clock += 5;
    engine.tick();
    engine.receive(engine.generation, null, 200, engine.list("needs_action"));
    engine.receive(engine.generation, op, 503, null);
    Test.assertEqual(engine.due, engine.clock + 15);
    return true;
}

(:test)
function failedReceiptRemovalStopsNextRequest(logger) {
    var engine = new TestSyncEngine();
    var op = engine.intent(true);
    engine.queue["ops"].add(op);
    engine.rejectWrites = true;
    engine.receive(engine.generation, op, 200, {"operation_id" => "install-1", "uid" => "milk", "result" => "completed", "replayed" => true});
    Test.assertEqual(engine.pendingCount(), 1);
    Test.assertEqual(engine.requests.size(), 0);
    Test.assert(engine.storageBroken);
    return true;
}

(:test)
function listValidation(logger) {
    var engine = new TestSyncEngine();
    Test.assert(engine.validList(engine.list("needs_action")));
    var data = engine.list("needs_action");
    data["items"].add(data["items"][0]);
    Test.assert(!engine.validList(data));
    Test.assert(!engine.validList(null));
    Test.assert(!engine.validOrigin("http://example.test"));
    Test.assert(!engine.validOrigin("https://user@example.test"));
    Test.assert(!engine.validOrigin("https://example.test/path"));
    return true;
}

(:test)
function missingAttemptedItemStillRequestsReceipt(logger) {
    var engine = new TestSyncEngine();
    var op = engine.intent(true);
    engine.queue["ops"].add(op);
    var data = engine.list("completed");
    data["items"] = [];
    engine.receive(engine.generation, null, 200, data);
    Test.assertEqual(engine.requests[0]["operation_id"], "install-1");
    Test.assertEqual(engine.pendingCount(), 1);
    engine.receive(engine.generation, op, 404, {"error" => "item_not_found"});
    Test.assertEqual(engine.pendingCount(), 0);
    Test.assertEqual(engine.values["queue.v1"]["ops"].size(), 0);
    return true;
}

(:test)
function proxy404CannotDiscardOperation(logger) {
    var engine = new TestSyncEngine();
    var op = engine.intent(true);
    engine.queue["ops"].add(op);
    engine.receive(engine.generation, op, 404, null);
    Test.assertEqual(engine.pendingCount(), 1);
    Test.assert(engine.values["queue.v1"]["halt"] != null);
    Test.assertEqual(engine.requests.size(), 0);
    return true;
}

(:test)
function permanentErrorsPreserveQueue(logger) {
    var codes = [400, 403, 409, 413, 507];
    for (var i = 0; i < codes.size(); i++) {
        var code = codes[i];
        var engine = new TestSyncEngine();
        var op = engine.intent(true);
        engine.queue["ops"].add(op);
        engine.receive(engine.generation, op, code, null);
        Test.assertEqual(engine.pendingCount(), 1);
        Test.assert(engine.values["queue.v1"]["halt"] != null);
        engine.clock += 100;
        engine.tick();
        Test.assertEqual(engine.requests.size(), 0);
    }
    return true;
}

(:test)
function selectionFollowsDisplayedUidAfterReorder(logger) {
    var engine = new TestSyncEngine();
    engine.selected = 0;
    engine.selectedUid = "milk";
    var data = engine.list("needs_action");
    data["items"] = [
        {"uid" => "bread", "summary" => "Bread", "status" => "needs_action"},
        data["items"][0]
    ];
    engine.receive(engine.generation, null, 200, data);
    var delegate = new ShoppingDelegate(engine);
    delegate.onSelect();
    Test.assertEqual(engine.queue["ops"][0]["uid"], "milk");
    Test.assertEqual(engine.selectedItem()["summary"], "Milk");
    return true;
}

(:test)
function removedSelectionCannotCompleteReplacementRow(logger) {
    var engine = new TestSyncEngine();
    engine.selected = 0;
    engine.selectedUid = "milk";
    var data = engine.list("needs_action");
    data["items"] = [{"uid" => "bread", "summary" => "Bread", "status" => "needs_action"}];
    engine.receive(engine.generation, null, 200, data);
    var delegate = new ShoppingDelegate(engine);
    delegate.onSelect();
    Test.assertEqual(engine.pendingCount(), 0);
    Test.assertEqual(engine.requests.size(), 0);
    Test.assert(engine.selectedItem() == null);
    return true;
}

(:test)
function foregroundReadsWaitTwentySeconds(logger) {
    var engine = new TestSyncEngine();
    engine.receive(engine.generation, null, 200, engine.list("needs_action"));
    Test.assertEqual(engine.due, engine.clock + 20);
    engine.clock += 19;
    engine.tick();
    Test.assertEqual(engine.requests.size(), 0);
    engine.clock += 1;
    engine.tick();
    Test.assertEqual(engine.requests.size(), 1);
    Test.assert(engine.requests[0] == null);
    return true;
}

(:test)
function jsonBudgetCountsEscapes(logger) {
    var engine = new TestSyncEngine();
    Test.assertEqual(engine.jsonStringSize(""), 2);
    Test.assertEqual(engine.jsonStringSize("milk"), 6);
    Test.assertEqual(engine.jsonStringSize("\"\\"), 6);
    Test.assertEqual(engine.jsonStringSize("\n"), 8);
    Test.assert(engine.headerText("key-id", 256));
    Test.assert(!engine.headerText("key\nid", 256));
    return true;
}
