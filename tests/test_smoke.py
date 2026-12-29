from dawnline import main


def test_main_prints_greeting(capsys):
    main()
    assert "dawnline" in capsys.readouterr().out
