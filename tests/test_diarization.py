from snappy.diarization import _best, _merge, validate_diarization_model
from snappy.models import TranscriptSegment, TranscriptWord

TOURS = [(0.0, 2.0, "SPEAKER_00"), (2.0, 5.0, "SPEAKER_01")]


def test_locuteur_dominant_et_repli_sur_le_plus_proche():
    assert _best(TOURS, 0.5, 1.5) == "SPEAKER_00"
    assert _best(TOURS, 4.0, 4.5) == "SPEAKER_01"
    assert _best(TOURS, 9.0, 9.5) == "SPEAKER_01"
    assert _best([], 0, 1) is None


def test_segment_scinde_au_changement_de_locuteur():
    mots = (TranscriptWord(0.1, 0.6, "Bonjour"), TranscriptWord(1.0, 1.5, "Paul"),
            TranscriptWord(2.2, 2.7, "Merci"), TranscriptWord(3.0, 3.4, "Marie"))
    sortie = _merge([TranscriptSegment(0.1, 3.4, "Bonjour Paul Merci Marie", words=mots)], TOURS)
    assert [(s.speaker, s.text) for s in sortie] == [("SPEAKER_00", "Bonjour Paul"), ("SPEAKER_01", "Merci Marie")]


def test_segment_sans_mots_garde_son_texte():
    sortie = _merge([TranscriptSegment(2.5, 4.0, "Texte importé")], TOURS)
    assert [(s.speaker, s.text) for s in sortie] == [("SPEAKER_01", "Texte importé")]


def test_validation_du_pipeline(tmp_path):
    assert validate_diarization_model("")[0] is False
    assert "introuvable" in validate_diarization_model(str(tmp_path / "absent"))[1]
    ok, detail = validate_diarization_model(str(tmp_path))
    assert not ok and "config.yaml" in detail


def test_config_yaml_piege_refuse(tmp_path):
    """config.yaml désigne la classe que pyannote instancie : seule une classe pyannote est acceptée."""
    for f in ("embedding/pytorch_model.bin", "segmentation/pytorch_model.bin", "plda/plda.npz", "plda/xvec_transform.npz"):
        (tmp_path / f).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / f).write_text("x")
    (tmp_path / "config.yaml").write_text("pipeline:\n  name: subprocess.Popen\n  params:\n    args: calc.exe\n")
    ok, detail = validate_diarization_model(str(tmp_path))
    assert not ok and "subprocess.Popen" in detail
    (tmp_path / "config.yaml").write_text("version: 3.1.0\npipeline:\n  name: pyannote.audio.pipelines.SpeakerDiarization\n  params:\n    clustering: VBxClustering\n")
    assert validate_diarization_model(str(tmp_path))[0] is True


def test_attribution_rapide_identique_au_parcours_complet():
    """_best ne regarde que les tours qui peuvent chevaucher : même résultat que l'ancien parcours de tous les tours."""
    import random
    from snappy.diarization import _Tours

    def complet(turns, start, end):
        label, best = None, 0.0
        for a, b, l in turns:
            ov = max(0.0, min(end, b) - max(start, a))
            if ov > best:
                best, label = ov, l
        if label is None and turns:
            mid = (start + end) / 2
            label = min(turns, key=lambda t: min(abs(mid - t[0]), abs(mid - t[1])))[2]
        return label

    rnd = random.Random(3)
    tours, t = [], 0.0
    while t < 600:
        d = rnd.uniform(0.3, 12)
        tours.append((t, t + d, f"SPEAKER_0{rnd.randint(0, 3)}"))
        t += d + rnd.choice((0.0, 0.0, rnd.uniform(-1, 2)))  # des chevauchements et des silences
    tours.sort(key=lambda x: x[0])
    index = _Tours(tours)
    for _ in range(3000):
        s = rnd.uniform(-5, 610)
        e = s + rnd.uniform(0, 3)
        assert _best(index, s, e) == complet(tours, s, e)


class _FauxPipeline:
    def __init__(self):
        self.segmentation_batch_size, self.embedding_batch_size, self.appareils = 1, 1, []

    def to(self, appareil):
        if appareil.type == "cuda" and self.refuse_cuda:
            raise RuntimeError("CUDA out of memory")
        self.appareils.append(appareil.type)
        return self


def _faux_pyannote(monkeypatch, tmp_path, cuda, refuse_cuda=False):
    import sys
    import types

    import snappy.diarization as d

    charges = []

    class Pipeline:
        @staticmethod
        def from_pretrained(chemin):
            p = _FauxPipeline()
            p.refuse_cuda = refuse_cuda
            charges.append(p)
            return p

    class Appareil:
        def __init__(self, nom):
            self.type = nom

    torch = types.SimpleNamespace(device=Appareil, cuda=types.SimpleNamespace(is_available=lambda: cuda))
    pyannote = types.ModuleType("pyannote")
    audio = types.ModuleType("pyannote.audio")
    audio.Pipeline = Pipeline
    pyannote.audio = audio
    monkeypatch.setitem(sys.modules, "torch", torch)
    monkeypatch.setitem(sys.modules, "pyannote", pyannote)
    monkeypatch.setitem(sys.modules, "pyannote.audio", audio)
    monkeypatch.setattr(d, "_PIPELINE", {"chemin": None, "pipeline": None, "appareil": "cpu"})
    monkeypatch.setattr(d, "validate_diarization_model", lambda chemin: (True, chemin))
    return d, charges


def test_pipeline_garde_en_memoire_par_lots_et_sur_la_carte(monkeypatch, tmp_path):
    d, charges = _faux_pyannote(monkeypatch, tmp_path, cuda=True)
    p = d._pipeline("modele")
    assert d._pipeline("modele") is p and len(charges) == 1  # pas relu à la 2e identification
    assert (p.segmentation_batch_size, p.embedding_batch_size) == (32, 32)
    assert p.appareils == ["cuda"] and d.appareil_utilise() == "cuda"
    d._pipeline("autre")
    assert len(charges) == 2  # autre modèle : rechargé


def test_pipeline_reste_sur_le_processeur_sans_carte_ou_si_elle_refuse(monkeypatch, tmp_path):
    d, _ = _faux_pyannote(monkeypatch, tmp_path, cuda=False)
    assert d._pipeline("modele").appareils == [] and d.appareil_utilise() == "cpu"
    d, _ = _faux_pyannote(monkeypatch, tmp_path, cuda=True, refuse_cuda=True)
    assert d._pipeline("modele").appareils == ["cpu"] and d.appareil_utilise() == "cpu"
