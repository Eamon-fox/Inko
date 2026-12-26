"""Construct a private Apple Shortcuts workflow. Never write the unsigned payload on Windows."""

import os, plistlib, uuid

ENDPOINT = os.environ.get("VOICEINK_ENDPOINT", "https://example.invalid/voiceink/transcribe")


def uid():
    return str(uuid.uuid4()).upper()


def string(s):
    return {"Value": {"string": s, "attachmentsByRange": {}}, "WFSerializationType": "WFTextTokenString"}


def out(a, name):
    return {
        "Value": {"Type": "ActionOutput", "OutputName": name, "OutputUUID": a},
        "WFSerializationType": "WFTextTokenAttachment",
    }


def dictionary(data):
    items = [{"WFItemType": 0, "WFKey": string(k), "WFValue": string(v)} for k, v in data.items()]
    return {
        "Value": {"WFDictionaryFieldValueItems": items},
        "WFSerializationType": "WFDictionaryFieldValue",
    }


def build(token, word=False):
    actions = []

    def add(name, **p):
        p["UUID"] = uid()
        actions.append(
            {"WFWorkflowActionIdentifier": "is.workflow.actions." + name, "WFWorkflowActionParameters": p}
        )
        return p["UUID"]

    rec = add(
        "recordaudio",
        WFRecordingCompression="Normal",
        WFRecordingStart="Immediately",
        WFRecordingEnd="On Tap",
    )
    response = add(
        "downloadurl",
        WFURL=string(ENDPOINT),
        WFHTTPMethod="POST",
        WFHTTPBodyType="File",
        WFHTTPHeaders=dictionary({"X-VoiceInk-Token": token}),
        ShowHeaders=True,
        WFFormValues=dictionary({}),
        WFRequestVariable=out(rec, "Recorded Audio"),
    )
    val = add(
        "getvalueforkey",
        WFInput=out(response, "Contents of URL"),
        WFGetDictionaryValueType="Value",
        WFDictionaryKey=string("text"),
    )
    group = uid()
    add(
        "conditional",
        GroupingIdentifier=group,
        WFControlFlowMode=0,
        WFCondition=100,
        WFInput={"Type": "Variable", "Variable": out(val, "Dictionary Value")},
    )
    add("setclipboard", WFInput=out(val, "Dictionary Value"), WFLocalOnly=True)
    add("vibrate")
    # Keep recognition text out of notification previews. Do not re-read the clipboard.
    add(
        "notification",
        WFNotificationActionTitle="Inko · 已复制",
        WFNotificationActionBody="现在可以粘贴了",
        WFNotificationActionSound=False,
    )
    add("conditional", GroupingIdentifier=group, WFControlFlowMode=1)
    add(
        "alert",
        WFAlertActionTitle="Inko",
        WFAlertActionMessage="未收到文字，剪贴板已保留。请检查录音和网络再试。",
        WFAlertActionCancelButtonShown=False,
    )
    add("conditional", GroupingIdentifier=group, WFControlFlowMode=2)
    if word:
        actions.clear()
        entry = add("ask", WFAskActionPrompt="输入正确拼写，点完成加入手机词典", WFInputType="Text")
        reply = add("downloadurl", WFURL=string(ENDPOINT.rsplit("/", 1)[0] + "/word"),
                    WFHTTPMethod="POST", WFHTTPBodyType="File", ShowHeaders=True,
                    WFHTTPHeaders=dictionary({"X-VoiceInk-Token": token}),
                    WFRequestVariable=out(entry, "Provided Input"))
        add("getvalueforkey", WFInput=out(reply, "Contents of URL"),
            WFGetDictionaryValueType="Value", WFDictionaryKey=string("message"))
        add("showresult", Text=out(actions[-1]["WFWorkflowActionParameters"]["UUID"], "Dictionary Value"))
    workflow = {
        "WFWorkflowName": "Inko 加词" if word else "Inko",
        "WFWorkflowClientVersion": "2600.0",
        "WFWorkflowMinimumClientVersion": 1113,
        "WFWorkflowMinimumClientVersionString": "1113",
        "WFWorkflowHasOutputFallback": False,
        "WFWorkflowImportQuestions": [],
        "WFWorkflowInputContentItemClasses": [],
        "WFWorkflowOutputContentItemClasses": [],
        "WFWorkflowTypes": [],
        "WFWorkflowIcon": {"WFWorkflowIconStartColor": 4282601983, "WFWorkflowIconGlyphNumber": 59415},
        "WFWorkflowActions": actions,
    }
    return plistlib.dumps(workflow, fmt=plistlib.FMT_BINARY, sort_keys=False)


if __name__ == "__main__":
    wf = plistlib.loads(build("test"))
    actions = wf["WFWorkflowActions"]
    names = [a["WFWorkflowActionIdentifier"].split(".")[-1] for a in actions]
    assert names == [
        "recordaudio", "downloadurl", "getvalueforkey", "conditional", "setclipboard",
        "vibrate", "notification", "conditional", "alert", "conditional",
    ]
    params = [a["WFWorkflowActionParameters"] for a in actions]
    assert [params[i]["WFControlFlowMode"] for i in (3, 7, 9)] == [0, 1, 2]
    assert len({params[i]["GroupingIdentifier"] for i in (3, 7, 9)}) == 1
    assert params[4]["WFInput"]["Value"]["OutputUUID"] == params[2]["UUID"]
    assert params[4]["WFLocalOnly"] and params[6]["WFNotificationActionSound"] is False
    assert "已复制" in params[6]["WFNotificationActionTitle"]
    assert "粘贴" in params[6]["WFNotificationActionBody"]
    assert len(plistlib.loads(build("test", word=True))["WFWorkflowActions"]) == 4
    assert (
        actions[1]["WFWorkflowActionParameters"]["WFRequestVariable"]["Value"]["OutputUUID"]
        == actions[0]["WFWorkflowActionParameters"]["UUID"]
    )
    print("Action graph verified")
