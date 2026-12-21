"""Check consent UX on a disposable local endpoint. No directory sync or model actions."""
from pathlib import Path
import base64
import io
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from p07_support import App, V, evidence_arg, version, work, write_json
sys.path.insert(0, str(V))
from atelier2 import control
from PIL import Image
from p07_ui import browser, close, snap, submit


def test(folder,out):
    app=App(folder,19278)
    checks=[]
    report=dict(version=version(),calls=app.calls,checks=checks)
    def note(message,**fields):
        checks.append(dict(message=message,**fields))
        print(message,flush=True)
    with app:
        def api(route,data=None):
            return control.visit(app.home,"/api/"+route,data)
        def settings(kind):
            return api("providers")[kind+"s"]
        api("provider/change",dict(id="near",kind="connection",rev=0,enabled=True,name="收件 · 本机",
                                   localEndpoint=True,base="http://127.0.0.1:19279/v1"))
        for v,color in enumerate(["#507f8c","#cc9552"]):
            buf=io.BytesIO()
            Image.new("RGB",(240,165),color).save(buf,"PNG")
            got=api("material/import",dict(id="swatch",version=v,purpose="actor",label="测试色块",
                data=base64.b64encode(buf.getvalue()).decode("ascii")))
            assert got["version"]==v+1
        with browser(app,folder/"gui",report,out) as p:
            p.locator("#models").click()
            def modal(key):
                return p.locator("#modal "+key)
            def act(key):
                modal("[data-act="+key+"]").click()
            def home():
                modal(".cfg-tab.on[data-kind=providers]").wait_for()
                modal("[data-act=model-judge-perm]").wait_for()
            def access(v):
                modal('select[name="access"]').select_option(v)
                submit(p)
                home()
            def material(v,kind):
                modal('[data-act=material-scope][data-version="'+str(v)+'"]:not([data-allow])').click()
                modal('[data-act=material-scope][data-allow='+kind+']').click()
                modal(".material-ref img").evaluate("x=>x.decode()")
                assert "127.0.0.1:19279" in modal(".modal-body").inner_text()
            def lib():
                modal(".cfg-tab[data-kind=library]").click()
                modal("[data-act=material-add]").wait_for()
            home()
            lib()
            material(1,"yes")
            snap(p,out,"single")
            act("cancel-modal")
            modal("[data-allow=yes]").wait_for()
            assert settings("permission")==[]
            act("manage")
            material(1,"yes")
            submit(p)
            modal("[data-act=material-add]").wait_for()
            one,=settings("permission")
            assert one["enabled"] and one["connectionRev"]==1 and one["version"]==1
            material(1,"no")
            submit(p)
            modal("[data-act=material-add]").wait_for()
            one,=settings("permission")
            assert not one["enabled"] and one["rev"]==2
            note("cancel / allow / block v1, no permission for v2")
            modal(".cfg-tab[data-kind=providers]").click()
            home()
            act("model-judge-perm")
            assert modal("select[name=access]").input_value()=="off"
            access("limited")
            jp,=settings("judge_permission")
            assert jp["enabled"] and jp["allowCandidates"] and not jp["allowReferences"]
            act("model-judge-perm")
            access("full")
            jp,=settings("judge_permission")
            assert jp["allowReferences"] and jp["rev"]==2
            act("model-judge-perm")
            snap(p,out,"judge")
            access("off")
            jp,=settings("judge_permission")
            assert not jp["enabled"] and not jp["allowReferences"] and not jp["allowCandidates"]
            note("visual review defaults closed, candidates only, comparisons, off")
            for scope,target,level in (("entity","actor","limited"),("world","campus","full"),("all","*","limited")):
                act("model-world-perm")
                modal("select[name=scope]").select_option(scope)
                if scope!="all":
                    modal("input[name=target]").fill(target)
                assert modal("input[name=target]").is_disabled()==(scope=="all")
                submit(p)
                modal("select[name=access]").wait_for()
                if scope=="all":snap(p,out,"all")
                assert modal("select[name=access]").input_value()=="off"
                access(level)
                rec,=[v for v in settings("world_permission") if v["scopeTarget"]==target]
                assert rec["enabled"] and rec["allowJudge"]==(level=="full")
            act("model-world-perm")
            modal("select[name=scope]").select_option(
                modal("select[name=scope] option").filter(has_text="全部世界").last.get_attribute("value"))
            submit(p)
            assert modal("select[name=access]").input_value()=="limited"
            access("off")
            assert {x["scopeTarget"] for x in settings("world_permission") if x["enabled"]}=={"actor","campus"}
            note("distinct entity, world, wildcard incl future, selective revoke")
            lib()
            material(2,"yes")
            api("provider/change",dict(id="near",kind="connection",rev=1,name="接收方已改名"))
            submit(p)
            modal(".modal-error:not([hidden])").wait_for()
            assert "接收方已更改" in modal(".modal-error").inner_text()
            assert len(settings("permission"))==1
            snap(p,out,"conflict")
            close(p)
            p.locator("#models").click()
            home()
            act("model-judge-perm")
            api("provider/change",dict(kind="judge_permission",connection="near",connectionRev=2,rev=3,enabled=True,
                                      allowCandidates=True,allowReferences=False))
            modal("select[name=access]").select_option("full")
            submit(p)
            modal(".modal-error:not([hidden])").wait_for()
            assert "别处更新" in modal(".modal-error").inner_text()
            jp,=settings("judge_permission")
            assert jp["enabled"] and not jp["allowReferences"] and jp["rev"]==4
            assert report["sessions"][-1]["http"]==[["/api/provider/change",409]]*2
            note("stale receiver and concurrent consent both rejected",status=[409,409])
            close(p)
        app.restart()
        assert len(settings("permission"))==1
        assert len(settings("world_permission"))==3
        assert settings("judge_permission")[0]["rev"]==4
        summary=api("actions")
        assert not summary["actions"]
        note("cold restart preserves grants and zero actions")
    if out:write_json(out/"permissions.json",{**report,"passed":True})


if __name__=="__main__":
    with work() as folder:test(folder,evidence_arg(sys.argv))
