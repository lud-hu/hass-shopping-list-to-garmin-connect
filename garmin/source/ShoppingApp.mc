import Toybox.Application;
import Toybox.WatchUi;

class ShoppingApp extends Application.AppBase {
    var engine;

    function initialize() {
        AppBase.initialize();
    }

    function onStart(state) {
        engine = new SyncEngine();
        engine.load();
        engine.configure();
    }

    function getInitialView() {
        return [new ShoppingView(engine), new ShoppingDelegate(engine)];
    }

    function onSettingsChanged() {
        engine.configure();
        WatchUi.requestUpdate();
    }

    function onStop(state) {
        engine.stop();
    }
}
