from acb.messages.authentication import Login


def test_a_latin_1_user_name_is_written_back_as_it_came() -> None:
    body = b"\x0c\0testplay\xe9r1\0"  # made up
    login = Login.decode(body)
    assert login.username == "testplay\xe9r1"
    assert login.encode() == body
