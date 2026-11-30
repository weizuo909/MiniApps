from unittest.mock import Mock
from app.engine import office

def test_healthy_office_session_quits_before_process_cleanup(monkeypatch):
    app=Mock()
    kill=Mock()
    monkeypatch.setattr(office,'_pid_alive',lambda pid:True)
    monkeypatch.setattr(office.subprocess,'run',kill)
    office._release_office_app(app,1234)
    app.Quit.assert_called_once_with()
    kill.assert_not_called()

def test_dead_office_process_does_not_receive_com_calls(monkeypatch):
    app=Mock()
    monkeypatch.setattr(office,'_pid_alive',lambda pid:False)
    office._release_office_app(app,1234)
    app.Quit.assert_not_called()

def test_failed_quit_only_terminates_owned_process(monkeypatch):
    app=Mock();app.Quit.side_effect=RuntimeError('COM disconnected')
    kill=Mock()
    monkeypatch.setattr(office,'_pid_alive',lambda pid:True)
    monkeypatch.setattr(office.subprocess,'run',kill)
    office._release_office_app(app,1234)
    assert kill.call_args.args[0]==['taskkill','/PID','1234','/F']

def test_unknown_pid_never_terminates_office_by_name(monkeypatch):
    app=Mock();app.Quit.side_effect=RuntimeError('COM disconnected')
    kill=Mock();monkeypatch.setattr(office.subprocess,'run',kill)
    office._release_office_app(app,None)
    kill.assert_not_called()
