"""Phrases parasites en live : Whisper recopiait le glossaire (et sa consigne) sur les silences."""
from types import SimpleNamespace

import numpy as np

from snappy.transcription.whisper import LocalWhisperProvider, est_echo_du_glossaire


def test_consigne_recopiee_ecartee():
    assert est_echo_du_glossaire("FME panne Vocabulaire et noms propres possibles", "FME panne")
    assert est_echo_du_glossaire("Vocabulaire et noms propres possibles : FME, panne.", "")


def test_glossaire_seul_ecarte():
    assert est_echo_du_glossaire("FME, panne.", "FME panne")
    assert est_echo_du_glossaire("Fme Panne", "FME   panne")


def test_vraie_parole_conservee():
    assert not est_echo_du_glossaire("La FME est en panne depuis ce matin.", "FME panne")
    assert not est_echo_du_glossaire("Bonjour à tous.", "FME panne")
    assert not est_echo_du_glossaire("FME panne", "")


def test_un_seul_mot_du_glossaire_depend_du_doute():
    assert not est_echo_du_glossaire("FME.", "FME panne", no_speech_prob=0.05)
    assert est_echo_du_glossaire("FME.", "FME panne", no_speech_prob=0.6)


def test_transcription_filtre_et_sans_consigne():
    appel = {}

    class Modele:
        def transcribe(self, audio, **kw):
            appel.update(kw)
            seg = lambda t, p=0.0: SimpleNamespace(text=t, start=0.0, end=1.0, words=[], no_speech_prob=p)
            return iter([seg(" FME panne Vocabulaire et noms propres possibles"), seg(" La FME redémarre.")]), None

    p = LocalWhisperProvider.__new__(LocalWhisperProvider)
    p.configure(True, "FME, panne")
    p.model = Modele()
    segs = list(p.transcribe_stream(np.zeros(16000, dtype=np.int16), 10.0, "fr"))
    assert [s.text for s in segs] == ["La FME redémarre."]
    assert appel.get("initial_prompt") is None
    assert appel["hotwords"] == "FME panne"
