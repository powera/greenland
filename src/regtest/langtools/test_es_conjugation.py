"""Tests for rule-based Spanish verb conjugation."""

import unittest

from langtools.es.conjugation import (
    conjugate,
    conjugate_for_dialect,
    conjugate_safe,
    get_compound_base,
    get_stem,
    get_verb_class,
    is_reflexive,
    uses_ustedes,
)


class TestVerbClassification(unittest.TestCase):
    def test_ar_verbs(self) -> None:
        self.assertEqual(get_verb_class("hablar"), "ar")
        self.assertEqual(get_verb_class("pensar"), "ar")

    def test_er_verbs(self) -> None:
        self.assertEqual(get_verb_class("comer"), "er")
        self.assertEqual(get_verb_class("tener"), "er")

    def test_ir_verbs(self) -> None:
        self.assertEqual(get_verb_class("vivir"), "ir")
        self.assertEqual(get_verb_class("reír"), "ir")

    def test_invalid(self) -> None:
        self.assertIsNone(get_verb_class("casa"))
        self.assertIsNone(get_verb_class(""))

    def test_stem(self) -> None:
        self.assertEqual(get_stem("hablar"), "habl")
        self.assertEqual(get_stem("comer"), "com")
        self.assertEqual(get_stem("vivir"), "viv")


class TestRegularAR(unittest.TestCase):
    """Test regular -ar verb: hablar."""

    def setUp(self) -> None:
        result = conjugate("hablar")
        self.assertIsNotNone(result)
        assert result is not None
        self.forms = result

    def test_present(self) -> None:
        self.assertEqual(self.forms["1s_present"], "hablo")
        self.assertEqual(self.forms["2s_present"], "hablas")
        self.assertEqual(self.forms["3s_present"], "habla")
        self.assertEqual(self.forms["1p_present"], "hablamos")
        self.assertEqual(self.forms["2p_present"], "habláis")
        self.assertEqual(self.forms["3p_present"], "hablan")

    def test_preterite(self) -> None:
        self.assertEqual(self.forms["1s_preterite"], "hablé")
        self.assertEqual(self.forms["2s_preterite"], "hablaste")
        self.assertEqual(self.forms["3s_preterite"], "habló")
        self.assertEqual(self.forms["1p_preterite"], "hablamos")
        self.assertEqual(self.forms["2p_preterite"], "hablasteis")
        self.assertEqual(self.forms["3p_preterite"], "hablaron")

    def test_imperfect(self) -> None:
        self.assertEqual(self.forms["1s_imperfect"], "hablaba")
        self.assertEqual(self.forms["2s_imperfect"], "hablabas")
        self.assertEqual(self.forms["3s_imperfect"], "hablaba")
        self.assertEqual(self.forms["1p_imperfect"], "hablábamos")
        self.assertEqual(self.forms["2p_imperfect"], "hablabais")
        self.assertEqual(self.forms["3p_imperfect"], "hablaban")

    def test_future(self) -> None:
        self.assertEqual(self.forms["1s_future"], "hablaré")
        self.assertEqual(self.forms["2s_future"], "hablarás")
        self.assertEqual(self.forms["3s_future"], "hablará")
        self.assertEqual(self.forms["1p_future"], "hablaremos")
        self.assertEqual(self.forms["2p_future"], "hablaréis")
        self.assertEqual(self.forms["3p_future"], "hablarán")

    def test_conditional(self) -> None:
        self.assertEqual(self.forms["1s_conditional"], "hablaría")
        self.assertEqual(self.forms["2s_conditional"], "hablarías")
        self.assertEqual(self.forms["3s_conditional"], "hablaría")
        self.assertEqual(self.forms["1p_conditional"], "hablaríamos")
        self.assertEqual(self.forms["2p_conditional"], "hablaríais")
        self.assertEqual(self.forms["3p_conditional"], "hablarían")

    def test_subjunctive_present(self) -> None:
        self.assertEqual(self.forms["1s_subjunctive_present"], "hable")
        self.assertEqual(self.forms["2s_subjunctive_present"], "hables")
        self.assertEqual(self.forms["3s_subjunctive_present"], "hable")
        self.assertEqual(self.forms["1p_subjunctive_present"], "hablemos")
        self.assertEqual(self.forms["2p_subjunctive_present"], "habléis")
        self.assertEqual(self.forms["3p_subjunctive_present"], "hablen")

    def test_imperative(self) -> None:
        self.assertEqual(self.forms["2s_imperative"], "habla")
        self.assertEqual(self.forms["3s_imperative"], "hable")
        self.assertEqual(self.forms["1p_imperative"], "hablemos")
        self.assertEqual(self.forms["2p_imperative"], "hablad")
        self.assertEqual(self.forms["3p_imperative"], "hablen")

    def test_nonfinite(self) -> None:
        self.assertEqual(self.forms["infinitive"], "hablar")
        self.assertEqual(self.forms["gerund"], "hablando")
        self.assertEqual(self.forms["past_participle"], "hablado")


class TestRegularER(unittest.TestCase):
    """Test regular -er verb: comer."""

    def setUp(self) -> None:
        result = conjugate("comer")
        self.assertIsNotNone(result)
        assert result is not None
        self.forms = result

    def test_present(self) -> None:
        self.assertEqual(self.forms["1s_present"], "como")
        self.assertEqual(self.forms["2s_present"], "comes")
        self.assertEqual(self.forms["3s_present"], "come")
        self.assertEqual(self.forms["1p_present"], "comemos")
        self.assertEqual(self.forms["2p_present"], "coméis")
        self.assertEqual(self.forms["3p_present"], "comen")

    def test_preterite(self) -> None:
        self.assertEqual(self.forms["1s_preterite"], "comí")
        self.assertEqual(self.forms["3s_preterite"], "comió")

    def test_nonfinite(self) -> None:
        self.assertEqual(self.forms["gerund"], "comiendo")
        self.assertEqual(self.forms["past_participle"], "comido")


class TestRegularIR(unittest.TestCase):
    """Test regular -ir verb: vivir."""

    def setUp(self) -> None:
        result = conjugate("vivir")
        self.assertIsNotNone(result)
        assert result is not None
        self.forms = result

    def test_present(self) -> None:
        self.assertEqual(self.forms["1s_present"], "vivo")
        self.assertEqual(self.forms["2s_present"], "vives")
        self.assertEqual(self.forms["3s_present"], "vive")
        self.assertEqual(self.forms["1p_present"], "vivimos")
        self.assertEqual(self.forms["2p_present"], "vivís")
        self.assertEqual(self.forms["3p_present"], "viven")

    def test_nonfinite(self) -> None:
        self.assertEqual(self.forms["gerund"], "viviendo")
        self.assertEqual(self.forms["past_participle"], "vivido")


class TestStemChanging(unittest.TestCase):
    """Test stem-changing verbs."""

    def test_e_to_ie_ar(self) -> None:
        forms = conjugate("pensar")
        assert forms is not None
        self.assertEqual(forms["1s_present"], "pienso")
        self.assertEqual(forms["2s_present"], "piensas")
        self.assertEqual(forms["3s_present"], "piensa")
        self.assertEqual(forms["1p_present"], "pensamos")  # no change
        self.assertEqual(forms["2p_present"], "pensáis")  # no change
        self.assertEqual(forms["3p_present"], "piensan")

    def test_o_to_ue(self) -> None:
        forms = conjugate("contar")
        assert forms is not None
        self.assertEqual(forms["1s_present"], "cuento")
        self.assertEqual(forms["2s_present"], "cuentas")
        self.assertEqual(forms["1p_present"], "contamos")  # no change
        self.assertEqual(forms["3p_present"], "cuentan")

    def test_e_to_i(self) -> None:
        forms = conjugate("pedir")
        assert forms is not None
        self.assertEqual(forms["1s_present"], "pido")
        self.assertEqual(forms["2s_present"], "pides")
        self.assertEqual(forms["1p_present"], "pedimos")  # no change
        self.assertEqual(forms["3p_present"], "piden")

    def test_u_to_ue(self) -> None:
        forms = conjugate("jugar")
        assert forms is not None
        self.assertEqual(forms["1s_present"], "juego")
        self.assertEqual(forms["3s_present"], "juega")
        self.assertEqual(forms["1p_present"], "jugamos")

    def test_ir_preterite_stem_change(self) -> None:
        """For -ir stem-changers, 3s and 3p preterite get e→i or o→u."""
        forms = conjugate("dormir")
        assert forms is not None
        self.assertEqual(forms["3s_preterite"], "durmió")
        self.assertEqual(forms["3p_preterite"], "durmieron")
        self.assertEqual(forms["1s_preterite"], "dormí")  # no change

        forms2 = conjugate("pedir")
        assert forms2 is not None
        self.assertEqual(forms2["3s_preterite"], "pidió")
        self.assertEqual(forms2["3p_preterite"], "pidieron")

    def test_ir_gerund_stem_change(self) -> None:
        forms = conjugate("dormir")
        assert forms is not None
        self.assertEqual(forms["gerund"], "durmiendo")

        forms2 = conjugate("pedir")
        assert forms2 is not None
        self.assertEqual(forms2["gerund"], "pidiendo")


class TestIrregularFutureStem(unittest.TestCase):
    def test_tener(self) -> None:
        forms = conjugate("tener")
        assert forms is not None
        self.assertEqual(forms["1s_future"], "tendré")
        self.assertEqual(forms["2s_future"], "tendrás")
        self.assertEqual(forms["1s_conditional"], "tendría")

    def test_hacer(self) -> None:
        forms = conjugate("hacer")
        assert forms is not None
        self.assertEqual(forms["1s_future"], "haré")
        self.assertEqual(forms["3s_future"], "hará")

    def test_decir(self) -> None:
        forms = conjugate("decir")
        assert forms is not None
        self.assertEqual(forms["1s_future"], "diré")

    def test_salir(self) -> None:
        forms = conjugate("salir")
        assert forms is not None
        self.assertEqual(forms["1s_future"], "saldré")
        self.assertEqual(forms["1s_conditional"], "saldría")


class TestIrregularPreterite(unittest.TestCase):
    def test_tener(self) -> None:
        forms = conjugate("tener")
        assert forms is not None
        self.assertEqual(forms["1s_preterite"], "tuve")
        self.assertEqual(forms["3s_preterite"], "tuvo")
        self.assertEqual(forms["3p_preterite"], "tuvieron")

    def test_hacer(self) -> None:
        forms = conjugate("hacer")
        assert forms is not None
        self.assertEqual(forms["1s_preterite"], "hice")
        self.assertEqual(forms["3s_preterite"], "hizo")

    def test_decir(self) -> None:
        forms = conjugate("decir")
        assert forms is not None
        self.assertEqual(forms["1s_preterite"], "dije")
        self.assertEqual(forms["3p_preterite"], "dijeron")  # -eron not -ieron

    def test_conducir(self) -> None:
        forms = conjugate("conducir")
        assert forms is not None
        self.assertEqual(forms["1s_preterite"], "conduje")
        self.assertEqual(forms["3p_preterite"], "condujeron")


class TestIrregular1sPresent(unittest.TestCase):
    def test_conocer(self) -> None:
        forms = conjugate("conocer")
        assert forms is not None
        self.assertEqual(forms["1s_present"], "conozco")
        self.assertEqual(forms["2s_present"], "conoces")  # regular otherwise

    def test_hacer(self) -> None:
        forms = conjugate("hacer")
        assert forms is not None
        self.assertEqual(forms["1s_present"], "hago")

    def test_poner(self) -> None:
        forms = conjugate("poner")
        assert forms is not None
        self.assertEqual(forms["1s_present"], "pongo")

    def test_saber(self) -> None:
        forms = conjugate("saber")
        assert forms is not None
        self.assertEqual(forms["1s_present"], "sé")


class TestIrregularPastParticiple(unittest.TestCase):
    def test_escribir(self) -> None:
        forms = conjugate("escribir")
        assert forms is not None
        self.assertEqual(forms["past_participle"], "escrito")

    def test_hacer(self) -> None:
        forms = conjugate("hacer")
        assert forms is not None
        self.assertEqual(forms["past_participle"], "hecho")

    def test_volver(self) -> None:
        forms = conjugate("volver")
        assert forms is not None
        self.assertEqual(forms["past_participle"], "vuelto")


class TestFullyIrregular(unittest.TestCase):
    def test_ser_present(self) -> None:
        forms = conjugate("ser")
        assert forms is not None
        self.assertEqual(forms["1s_present"], "soy")
        self.assertEqual(forms["2s_present"], "eres")
        self.assertEqual(forms["3s_present"], "es")
        self.assertEqual(forms["1p_present"], "somos")
        self.assertEqual(forms["3p_present"], "son")

    def test_ser_preterite(self) -> None:
        forms = conjugate("ser")
        assert forms is not None
        self.assertEqual(forms["1s_preterite"], "fui")
        self.assertEqual(forms["3s_preterite"], "fue")

    def test_ser_imperfect(self) -> None:
        forms = conjugate("ser")
        assert forms is not None
        self.assertEqual(forms["1s_imperfect"], "era")
        self.assertEqual(forms["1p_imperfect"], "éramos")

    def test_ir_present(self) -> None:
        forms = conjugate("ir")
        assert forms is not None
        self.assertEqual(forms["1s_present"], "voy")
        self.assertEqual(forms["3s_present"], "va")
        self.assertEqual(forms["1p_present"], "vamos")

    def test_ir_imperfect(self) -> None:
        forms = conjugate("ir")
        assert forms is not None
        self.assertEqual(forms["1s_imperfect"], "iba")

    def test_haber(self) -> None:
        forms = conjugate("haber")
        assert forms is not None
        self.assertEqual(forms["1s_present"], "he")
        self.assertEqual(forms["3s_present"], "ha")

    def test_estar(self) -> None:
        forms = conjugate("estar")
        assert forms is not None
        self.assertEqual(forms["1s_present"], "estoy")
        self.assertEqual(forms["3s_present"], "está")

    def test_dar(self) -> None:
        forms = conjugate("dar")
        assert forms is not None
        self.assertEqual(forms["1s_present"], "doy")
        self.assertEqual(forms["1s_preterite"], "di")
        self.assertEqual(forms["3s_preterite"], "dio")


class TestImperative(unittest.TestCase):
    def test_regular_ar(self) -> None:
        forms = conjugate("hablar")
        assert forms is not None
        self.assertEqual(forms["2s_imperative"], "habla")
        self.assertEqual(forms["2p_imperative"], "hablad")

    def test_irregular_tu(self) -> None:
        forms = conjugate("hacer")
        assert forms is not None
        self.assertEqual(forms["2s_imperative"], "haz")

        forms2 = conjugate("decir")
        assert forms2 is not None
        self.assertEqual(forms2["2s_imperative"], "di")

        forms3 = conjugate("poner")
        assert forms3 is not None
        self.assertEqual(forms3["2s_imperative"], "pon")

    def test_usted_from_subjunctive(self) -> None:
        forms = conjugate("hablar")
        assert forms is not None
        self.assertEqual(forms["3s_imperative"], forms["3s_subjunctive_present"])


class TestSubjunctiveFromIrregular1s(unittest.TestCase):
    """Subjunctive should derive from irregular 1s present stem."""

    def test_hacer_subjunctive(self) -> None:
        forms = conjugate("hacer")
        assert forms is not None
        self.assertEqual(forms["1s_subjunctive_present"], "haga")
        self.assertEqual(forms["2s_subjunctive_present"], "hagas")
        self.assertEqual(forms["3p_subjunctive_present"], "hagan")

    def test_tener_subjunctive(self) -> None:
        forms = conjugate("tener")
        assert forms is not None
        self.assertEqual(forms["1s_subjunctive_present"], "tenga")
        self.assertEqual(forms["3s_subjunctive_present"], "tenga")

    def test_conocer_subjunctive(self) -> None:
        forms = conjugate("conocer")
        assert forms is not None
        self.assertEqual(forms["1s_subjunctive_present"], "conozca")
        self.assertEqual(forms["3p_subjunctive_present"], "conozcan")


class TestVer(unittest.TestCase):
    """Test 'ver' which has multiple irregularities."""

    def test_present(self) -> None:
        forms = conjugate("ver")
        assert forms is not None
        self.assertEqual(forms["1s_present"], "veo")

    def test_imperfect(self) -> None:
        forms = conjugate("ver")
        assert forms is not None
        self.assertEqual(forms["1s_imperfect"], "veía")
        self.assertEqual(forms["3s_imperfect"], "veía")

    def test_past_participle(self) -> None:
        forms = conjugate("ver")
        assert forms is not None
        self.assertEqual(forms["past_participle"], "visto")


class TestGerundSpecialCases(unittest.TestCase):
    def test_leer(self) -> None:
        """Stem ends in vowel → -yendo."""
        forms = conjugate("leer")
        assert forms is not None
        self.assertEqual(forms["gerund"], "leyendo")

    def test_caer(self) -> None:
        forms = conjugate("caer")
        assert forms is not None
        self.assertEqual(forms["gerund"], "cayendo")


class TestSpellingChanges(unittest.TestCase):
    def test_buscar_preterite_yo(self) -> None:
        """buscar: c → qu before é in 1s preterite."""
        forms = conjugate("buscar")
        assert forms is not None
        self.assertEqual(forms["1s_preterite"], "busqué")
        self.assertEqual(forms["2s_preterite"], "buscaste")  # no change

    def test_llegar_preterite_yo(self) -> None:
        """llegar: g → gu before é in 1s preterite."""
        forms = conjugate("llegar")
        assert forms is not None
        self.assertEqual(forms["1s_preterite"], "llegué")

    def test_empezar_preterite_yo(self) -> None:
        """empezar: z → c before é in 1s preterite."""
        forms = conjugate("empezar")
        assert forms is not None
        self.assertEqual(forms["1s_preterite"], "empecé")

    def test_buscar_subjunctive(self) -> None:
        """buscar: c → qu before e in subjunctive."""
        forms = conjugate("buscar")
        assert forms is not None
        self.assertEqual(forms["1s_subjunctive_present"], "busque")
        self.assertEqual(forms["3p_subjunctive_present"], "busquen")

    def test_llegar_subjunctive(self) -> None:
        """llegar: g → gu before e in subjunctive."""
        forms = conjugate("llegar")
        assert forms is not None
        self.assertEqual(forms["1s_subjunctive_present"], "llegue")


class TestFormCompleteness(unittest.TestCase):
    """Ensure all expected form keys are present."""

    def test_all_keys_present(self) -> None:
        from langtools.es.types import VerbConjugation

        forms = conjugate("hablar")
        assert forms is not None
        for key in VerbConjugation.ALL_FORMS:
            self.assertIn(key, forms, f"Missing form key: {key}")

    def test_all_keys_nonempty(self) -> None:
        forms = conjugate("hablar")
        assert forms is not None
        for key, val in forms.items():
            self.assertTrue(val, f"Empty value for form key: {key}")


class TestConjugateSafe(unittest.TestCase):
    def test_invalid_returns_warning(self) -> None:
        forms, warnings = conjugate_safe("casa")
        self.assertEqual(forms, {})
        self.assertEqual(len(warnings), 1)

    def test_valid_no_warnings_for_known(self) -> None:
        forms, warnings = conjugate_safe("hablar")
        self.assertIn("1s_present", forms)
        self.assertEqual(warnings, [])

    def test_no_warning_for_rule_covered_spelling(self) -> None:
        """-cer/-ger/-guir spelling shifts are rules now, not guesses."""
        for verb in ("vencer", "florecer", "coger", "seguir", "averiguar"):
            forms, warnings = conjugate_safe(verb)
            self.assertIn("1s_present", forms)
            self.assertEqual(warnings, [], verb)

    def test_warning_for_lexically_ambiguous_iar(self) -> None:
        """cambiar glides but enviar accents, so an unlisted -iar verb is flagged."""
        forms, warnings = conjugate_safe("cambiar")
        self.assertIn("1s_present", forms)
        self.assertEqual(len(warnings), 1)

    def test_no_warning_for_listed_iar(self) -> None:
        _forms, warnings = conjugate_safe("enviar")
        self.assertEqual(warnings, [])


class TestUirVerbs(unittest.TestCase):
    """-uir verbs insert a consonantal y (construir, huir)."""

    def test_construir_present(self) -> None:
        forms = conjugate("construir")
        assert forms is not None
        self.assertEqual(forms["1s_present"], "construyo")
        self.assertEqual(forms["2s_present"], "construyes")
        self.assertEqual(forms["3s_present"], "construye")
        self.assertEqual(forms["1p_present"], "construimos")
        self.assertEqual(forms["2p_present"], "construís")
        self.assertEqual(forms["3p_present"], "construyen")

    def test_construir_preterite(self) -> None:
        forms = conjugate("construir")
        assert forms is not None
        self.assertEqual(forms["1s_preterite"], "construí")
        self.assertEqual(forms["3s_preterite"], "construyó")
        self.assertEqual(forms["3p_preterite"], "construyeron")

    def test_construir_subjunctive_and_nonfinite(self) -> None:
        forms = conjugate("construir")
        assert forms is not None
        self.assertEqual(forms["1s_subjunctive_present"], "construya")
        self.assertEqual(forms["1p_subjunctive_present"], "construyamos")
        self.assertEqual(forms["gerund"], "construyendo")
        self.assertEqual(forms["past_participle"], "construido")

    def test_huir(self) -> None:
        forms = conjugate("huir")
        assert forms is not None
        self.assertEqual(forms["1s_present"], "huyo")
        self.assertEqual(forms["3p_present"], "huyen")
        self.assertEqual(forms["3s_preterite"], "huyó")

    def test_guir_verbs_get_no_y(self) -> None:
        """-guir verbs are NOT -uir y-verbs; the u is a silent digraph."""
        forms = conjugate("seguir")
        assert forms is not None
        self.assertEqual(forms["1s_present"], "sigo")
        self.assertEqual(forms["2s_present"], "sigues")
        self.assertEqual(forms["3p_present"], "siguen")

    def test_distinguir_drops_u_before_o(self) -> None:
        forms = conjugate("distinguir")
        assert forms is not None
        self.assertEqual(forms["1s_present"], "distingo")
        self.assertEqual(forms["2s_present"], "distingues")


class TestUcirVerbs(unittest.TestCase):
    def test_conducir_present(self) -> None:
        forms = conjugate("conducir")
        assert forms is not None
        self.assertEqual(forms["1s_present"], "conduzco")
        self.assertEqual(forms["2s_present"], "conduces")

    def test_traducir_subjunctive(self) -> None:
        forms = conjugate("traducir")
        assert forms is not None
        self.assertEqual(forms["1s_subjunctive_present"], "traduzca")
        self.assertEqual(forms["3p_subjunctive_present"], "traduzcan")


class TestCerCirSpelling(unittest.TestCase):
    """A vowel before -cer/-cir gives -zco; a consonant gives c → z."""

    def test_vowel_stem_takes_zco(self) -> None:
        for infinitive, first_singular in [
            ("conocer", "conozco"),
            ("florecer", "florezco"),
            ("fortalecer", "fortalezco"),
            ("nacer", "nazco"),
            ("agradecer", "agradezco"),
            ("lucir", "luzco"),
        ]:
            forms = conjugate(infinitive)
            assert forms is not None
            self.assertEqual(forms["1s_present"], first_singular, infinitive)
            self.assertEqual(forms["2s_present"], get_stem(infinitive) + "es", infinitive)

    def test_vowel_stem_subjunctive(self) -> None:
        forms = conjugate("florecer")
        assert forms is not None
        self.assertEqual(
            [forms[f"{person}_subjunctive_present"] for person in ("1s", "2s", "1p", "3p")],
            ["florezca", "florezcas", "florezcamos", "florezcan"],
        )

    def test_consonant_stem_takes_c_to_z(self) -> None:
        for infinitive, first_singular, subjunctive in [
            ("vencer", "venzo", "venza"),
            ("convencer", "convenzo", "convenza"),
            ("ejercer", "ejerzo", "ejerza"),
            ("esparcir", "esparzo", "esparza"),
            ("zurcir", "zurzo", "zurza"),
        ]:
            forms = conjugate(infinitive)
            assert forms is not None
            self.assertEqual(forms["1s_present"], first_singular, infinitive)
            self.assertEqual(forms["1s_subjunctive_present"], subjunctive, infinitive)

    def test_mecer_escapes_the_vowel_rule(self) -> None:
        forms = conjugate("mecer")
        assert forms is not None
        self.assertEqual(forms["1s_present"], "mezo")
        self.assertEqual(forms["1s_subjunctive_present"], "meza")

    def test_cocer_combines_stem_change_and_c_to_z(self) -> None:
        forms = conjugate("cocer")
        assert forms is not None
        self.assertEqual(forms["1s_present"], "cuezo")
        self.assertEqual(forms["2s_present"], "cueces")
        self.assertEqual(forms["1p_present"], "cocemos")
        self.assertEqual(forms["1s_subjunctive_present"], "cueza")
        self.assertEqual(forms["1p_subjunctive_present"], "cozamos")

    def test_torcer(self) -> None:
        forms = conjugate("torcer")
        assert forms is not None
        self.assertEqual(forms["1s_present"], "tuerzo")
        self.assertEqual(forms["3s_present"], "tuerce")
        self.assertEqual(forms["1p_subjunctive_present"], "torzamos")


class TestGerGirQuirSpelling(unittest.TestCase):
    """The consonant sound stays put while the spelling moves."""

    def test_ger_gir_take_j_before_back_vowels(self) -> None:
        for infinitive, first_singular in [
            ("coger", "cojo"),
            ("escoger", "escojo"),
            ("recoger", "recojo"),
            ("proteger", "protejo"),
            ("emerger", "emerjo"),
            ("dirigir", "dirijo"),
            ("exigir", "exijo"),
            ("surgir", "surjo"),
        ]:
            forms = conjugate(infinitive)
            assert forms is not None
            self.assertEqual(forms["1s_present"], first_singular, infinitive)
            self.assertEqual(forms["1s_subjunctive_present"], first_singular[:-1] + "a")

    def test_ger_keeps_g_before_front_vowels(self) -> None:
        forms = conjugate("coger")
        assert forms is not None
        self.assertEqual(forms["2s_present"], "coges")
        self.assertEqual(forms["3p_present"], "cogen")
        self.assertEqual(forms["3s_preterite"], "cogió")

    def test_quir_takes_c_before_back_vowels(self) -> None:
        forms = conjugate("delinquir")
        assert forms is not None
        self.assertEqual(forms["1s_present"], "delinco")
        self.assertEqual(forms["2s_present"], "delinques")
        self.assertEqual(forms["1s_subjunctive_present"], "delinca")
        self.assertEqual(forms["gerund"], "delinquiendo")

    def test_guar_writes_dieresis_before_e(self) -> None:
        forms = conjugate("averiguar")
        assert forms is not None
        self.assertEqual(forms["1s_preterite"], "averigüé")
        self.assertEqual(forms["2s_preterite"], "averiguaste")
        self.assertEqual(forms["1s_subjunctive_present"], "averigüe")
        self.assertEqual(forms["1p_subjunctive_present"], "averigüemos")


class TestVowelStemPreterite(unittest.TestCase):
    """leer, creer, caer, oír: unstressed i → y, and a written hiatus elsewhere."""

    def test_leer_full_preterite(self) -> None:
        forms = conjugate("leer")
        assert forms is not None
        self.assertEqual(
            [forms[f"{person}_preterite"] for person in ("1s", "2s", "3s", "1p", "2p", "3p")],
            ["leí", "leíste", "leyó", "leímos", "leísteis", "leyeron"],
        )

    def test_creer_and_caer(self) -> None:
        creer = conjugate("creer")
        assert creer is not None
        self.assertEqual(creer["3s_preterite"], "creyó")
        self.assertEqual(creer["2s_preterite"], "creíste")
        self.assertEqual(creer["3p_preterite"], "creyeron")

        caer = conjugate("caer")
        assert caer is not None
        self.assertEqual(caer["3s_preterite"], "cayó")
        self.assertEqual(caer["1p_preterite"], "caímos")

    def test_oir_preterite(self) -> None:
        forms = conjugate("oír")
        assert forms is not None
        self.assertEqual(forms["1s_preterite"], "oí")
        self.assertEqual(forms["3s_preterite"], "oyó")
        self.assertEqual(forms["3p_preterite"], "oyeron")

    def test_past_participles_carry_the_hiatus_accent(self) -> None:
        for infinitive, participle in [
            ("leer", "leído"),
            ("creer", "creído"),
            ("caer", "caído"),
            ("oír", "oído"),
            ("poseer", "poseído"),
        ]:
            forms = conjugate(infinitive)
            assert forms is not None
            self.assertEqual(forms["past_participle"], participle, infinitive)

    def test_consonant_stems_keep_the_plain_participle(self) -> None:
        forms = conjugate("comer")
        assert forms is not None
        self.assertEqual(forms["past_participle"], "comido")


class TestPalatalStems(unittest.TestCase):
    """Stems in ñ / ll / ch swallow the i of -ió, -ieron and -iendo."""

    def test_gruñir(self) -> None:
        forms = conjugate("gruñir")
        assert forms is not None
        self.assertEqual(forms["3s_preterite"], "gruñó")
        self.assertEqual(forms["3p_preterite"], "gruñeron")
        self.assertEqual(forms["2s_preterite"], "gruñiste")
        self.assertEqual(forms["gerund"], "gruñendo")

    def test_bullir(self) -> None:
        forms = conjugate("bullir")
        assert forms is not None
        self.assertEqual(forms["3s_preterite"], "bulló")
        self.assertEqual(forms["3p_preterite"], "bulleron")
        self.assertEqual(forms["gerund"], "bullendo")

    def test_reñir_combines_with_the_stem_change(self) -> None:
        forms = conjugate("reñir")
        assert forms is not None
        self.assertEqual(forms["1s_present"], "riño")
        self.assertEqual(forms["1p_present"], "reñimos")
        self.assertEqual(forms["3s_preterite"], "riñó")
        self.assertEqual(forms["3p_preterite"], "riñeron")
        self.assertEqual(forms["gerund"], "riñendo")


class TestAccentedGlideVerbs(unittest.TestCase):
    """enviar → envío, actuar → actúo, but cambiar → cambio."""

    def test_listed_iar_verbs_accent_the_boot(self) -> None:
        forms = conjugate("enviar")
        assert forms is not None
        self.assertEqual(
            [forms[f"{person}_present"] for person in ("1s", "2s", "3s", "1p", "2p", "3p")],
            ["envío", "envías", "envía", "enviamos", "enviáis", "envían"],
        )
        self.assertEqual(forms["1s_subjunctive_present"], "envíe")
        self.assertEqual(forms["1p_subjunctive_present"], "enviemos")
        self.assertEqual(forms["1s_preterite"], "envié")

    def test_unlisted_iar_verbs_glide(self) -> None:
        for infinitive, first_singular in [
            ("cambiar", "cambio"),
            ("estudiar", "estudio"),
            ("limpiar", "limpio"),
            ("odiar", "odio"),
        ]:
            forms = conjugate(infinitive)
            assert forms is not None
            self.assertEqual(forms["1s_present"], first_singular, infinitive)

    def test_uar_accents_except_after_g_or_c(self) -> None:
        for infinitive, first_singular in [
            ("actuar", "actúo"),
            ("continuar", "continúo"),
            ("situar", "sitúo"),
            ("graduar", "gradúo"),
            ("evaluar", "evalúo"),
        ]:
            forms = conjugate(infinitive)
            assert forms is not None
            self.assertEqual(forms["1s_present"], first_singular, infinitive)

        for infinitive, first_singular in [
            ("averiguar", "averiguo"),
            ("evacuar", "evacuo"),
            ("adecuar", "adecuo"),
        ]:
            forms = conjugate(infinitive)
            assert forms is not None
            self.assertEqual(forms["1s_present"], first_singular, infinitive)


class TestOlerAndAdquirir(unittest.TestCase):
    def test_oler_writes_the_initial_diphthong_with_h(self) -> None:
        forms = conjugate("oler")
        assert forms is not None
        self.assertEqual(
            [forms[f"{person}_present"] for person in ("1s", "2s", "3s", "1p", "2p", "3p")],
            ["huelo", "hueles", "huele", "olemos", "oléis", "huelen"],
        )
        self.assertEqual(forms["1s_subjunctive_present"], "huela")
        self.assertEqual(forms["1p_subjunctive_present"], "olamos")
        self.assertEqual(forms["gerund"], "oliendo")

    def test_adquirir(self) -> None:
        forms = conjugate("adquirir")
        assert forms is not None
        self.assertEqual(forms["1s_present"], "adquiero")
        self.assertEqual(forms["3s_present"], "adquiere")
        self.assertEqual(forms["1p_present"], "adquirimos")
        self.assertEqual(forms["1s_subjunctive_present"], "adquiera")


class TestArStemChangeSpellingOrder(unittest.TestCase):
    """The stem change lands before the spelling fix: jugar → juegue."""

    def test_jugar_subjunctive(self) -> None:
        forms = conjugate("jugar")
        assert forms is not None
        self.assertEqual(
            [
                forms[f"{person}_subjunctive_present"]
                for person in ("1s", "2s", "3s", "1p", "2p", "3p")
            ],
            ["juegue", "juegues", "juegue", "juguemos", "juguéis", "jueguen"],
        )

    def test_g_and_z_stem_changers(self) -> None:
        for infinitive, boot, flat in [
            ("colgar", "cuelgue", "colguemos"),
            ("rogar", "ruegue", "roguemos"),
            ("negar", "niegue", "neguemos"),
            ("regar", "riegue", "reguemos"),
            ("forzar", "fuerce", "forcemos"),
            ("almorzar", "almuerce", "almorcemos"),
            ("empezar", "empiece", "empecemos"),
            ("comenzar", "comience", "comencemos"),
        ]:
            forms = conjugate(infinitive)
            assert forms is not None
            self.assertEqual(forms["1s_subjunctive_present"], boot, infinitive)
            self.assertEqual(forms["1p_subjunctive_present"], flat, infinitive)


class TestEirVerbs(unittest.TestCase):
    """reír, sonreír, freír: e → i plus a written hiatus."""

    def test_reir_present(self) -> None:
        forms = conjugate("reír")
        assert forms is not None
        self.assertEqual(
            [forms[f"{person}_present"] for person in ("1s", "2s", "3s", "1p", "2p", "3p")],
            ["río", "ríes", "ríe", "reímos", "reís", "ríen"],
        )

    def test_reir_preterite_and_subjunctive(self) -> None:
        forms = conjugate("reír")
        assert forms is not None
        self.assertEqual(
            [forms[f"{person}_preterite"] for person in ("1s", "2s", "3s", "1p", "2p", "3p")],
            ["reí", "reíste", "rio", "reímos", "reísteis", "rieron"],
        )
        self.assertEqual(
            [
                forms[f"{person}_subjunctive_present"]
                for person in ("1s", "2s", "3s", "1p", "2p", "3p")
            ],
            ["ría", "rías", "ría", "riamos", "riais", "rían"],
        )

    def test_reir_future_drops_the_infinitive_accent(self) -> None:
        forms = conjugate("reír")
        assert forms is not None
        self.assertEqual(forms["1s_future"], "reiré")
        self.assertEqual(forms["3p_future"], "reirán")
        self.assertEqual(forms["1s_conditional"], "reiría")

    def test_reir_nonfinite_and_imperative(self) -> None:
        forms = conjugate("reír")
        assert forms is not None
        self.assertEqual(forms["gerund"], "riendo")
        self.assertEqual(forms["past_participle"], "reído")
        self.assertEqual(forms["2s_imperative"], "ríe")
        self.assertEqual(forms["2p_imperative"], "reíd")

    def test_sonreir_takes_the_accent_on_the_third_singular(self) -> None:
        forms = conjugate("sonreír")
        assert forms is not None
        self.assertEqual(forms["1s_present"], "sonrío")
        self.assertEqual(forms["1p_present"], "sonreímos")
        self.assertEqual(forms["3s_preterite"], "sonrió")
        self.assertEqual(forms["3p_preterite"], "sonrieron")
        self.assertEqual(forms["gerund"], "sonriendo")

    def test_freir_keeps_its_irregular_participle(self) -> None:
        forms = conjugate("freír")
        assert forms is not None
        self.assertEqual(forms["1s_present"], "frío")
        self.assertEqual(forms["3s_preterite"], "frio")
        self.assertEqual(forms["past_participle"], "frito")


class TestReflexiveVerbs(unittest.TestCase):
    """Pronominal verbs: proclitic on finite forms, enclitic elsewhere."""

    def test_detection(self) -> None:
        self.assertTrue(is_reflexive("levantarse"))
        self.assertTrue(is_reflexive("irse"))
        self.assertFalse(is_reflexive("hablar"))
        self.assertFalse(is_reflexive("casa"))
        self.assertFalse(is_reflexive("darse cuenta"))

    def test_levantarse_present(self) -> None:
        forms = conjugate("levantarse")
        assert forms is not None
        self.assertEqual(
            [forms[f"{person}_present"] for person in ("1s", "2s", "3s", "1p", "2p", "3p")],
            [
                "me levanto",
                "te levantas",
                "se levanta",
                "nos levantamos",
                "os levantáis",
                "se levantan",
            ],
        )

    def test_levantarse_other_tenses(self) -> None:
        forms = conjugate("levantarse")
        assert forms is not None
        self.assertEqual(forms["1s_preterite"], "me levanté")
        self.assertEqual(forms["3s_imperfect"], "se levantaba")
        self.assertEqual(forms["1p_future"], "nos levantaremos")
        self.assertEqual(forms["2p_conditional"], "os levantaríais")
        self.assertEqual(forms["3p_subjunctive_present"], "se levanten")

    def test_levantarse_nonfinite_and_imperative(self) -> None:
        forms = conjugate("levantarse")
        assert forms is not None
        self.assertEqual(forms["infinitive"], "levantarse")
        self.assertEqual(forms["gerund"], "levantándose")
        self.assertEqual(forms["past_participle"], "levantado")
        self.assertEqual(
            [forms[f"{person}_imperative"] for person in ("2s", "3s", "1p", "2p", "3p")],
            ["levántate", "levántese", "levantémonos", "levantaos", "levántense"],
        )

    def test_reflexive_of_a_stem_changer(self) -> None:
        forms = conjugate("sentarse")
        assert forms is not None
        self.assertEqual(forms["1s_present"], "me siento")
        self.assertEqual(forms["1p_present"], "nos sentamos")
        self.assertEqual(forms["2s_imperative"], "siéntate")
        self.assertEqual(forms["2p_imperative"], "sentaos")

    def test_ir_verbs_keep_the_hiatus_in_the_vosotros_imperative(self) -> None:
        forms = conjugate("vestirse")
        assert forms is not None
        self.assertEqual(forms["2p_imperative"], "vestíos")
        self.assertEqual(forms["1p_imperative"], "vistámonos")

    def test_irse_keeps_the_d(self) -> None:
        forms = conjugate("irse")
        assert forms is not None
        self.assertEqual(forms["1s_present"], "me voy")
        self.assertEqual(forms["2s_imperative"], "vete")
        self.assertEqual(forms["1p_imperative"], "vámonos")
        self.assertEqual(forms["2p_imperative"], "idos")
        self.assertEqual(forms["gerund"], "yéndose")

    def test_reflexive_of_an_irregular_verb(self) -> None:
        forms = conjugate("ponerse")
        assert forms is not None
        self.assertEqual(forms["1s_present"], "me pongo")
        self.assertEqual(forms["1s_future"], "me pondré")
        self.assertEqual(forms["2s_imperative"], "ponte")
        self.assertEqual(forms["past_participle"], "puesto")

    def test_reflexive_of_an_eir_verb(self) -> None:
        forms = conjugate("reírse")
        assert forms is not None
        self.assertEqual(forms["1s_present"], "me río")
        self.assertEqual(forms["2s_imperative"], "ríete")
        self.assertEqual(forms["2p_imperative"], "reíos")
        self.assertEqual(forms["gerund"], "riéndose")

    def test_multiword_phrases_are_not_conjugated(self) -> None:
        self.assertIsNone(conjugate("darse cuenta"))
        self.assertIsNone(conjugate("estar de pie"))


class TestHighFrequencyIrregulars(unittest.TestCase):
    """The verbs a learner meets first, which are also the most irregular."""

    def test_tener(self) -> None:
        forms = conjugate("tener")
        assert forms is not None
        self.assertEqual(
            [forms[f"{person}_present"] for person in ("1s", "2s", "3s", "1p", "2p", "3p")],
            ["tengo", "tienes", "tiene", "tenemos", "tenéis", "tienen"],
        )
        self.assertEqual(forms["1s_future"], "tendré")
        self.assertEqual(forms["3s_preterite"], "tuvo")
        self.assertEqual(forms["1s_subjunctive_present"], "tenga")
        self.assertEqual(forms["2s_imperative"], "ten")

    def test_venir(self) -> None:
        forms = conjugate("venir")
        assert forms is not None
        self.assertEqual(
            [forms[f"{person}_present"] for person in ("1s", "2s", "3s", "1p", "2p", "3p")],
            ["vengo", "vienes", "viene", "venimos", "venís", "vienen"],
        )
        self.assertEqual(forms["3s_preterite"], "vino")
        self.assertEqual(forms["2s_imperative"], "ven")

    def test_decir(self) -> None:
        forms = conjugate("decir")
        assert forms is not None
        self.assertEqual(
            [forms[f"{person}_present"] for person in ("1s", "2s", "3s", "1p", "2p", "3p")],
            ["digo", "dices", "dice", "decimos", "decís", "dicen"],
        )
        self.assertEqual(forms["3p_preterite"], "dijeron")
        self.assertEqual(forms["1s_future"], "diré")
        self.assertEqual(forms["past_participle"], "dicho")

    def test_oir(self) -> None:
        forms = conjugate("oír")
        assert forms is not None
        self.assertEqual(
            [forms[f"{person}_present"] for person in ("1s", "2s", "3s", "1p", "2p", "3p")],
            ["oigo", "oyes", "oye", "oímos", "oís", "oyen"],
        )
        self.assertEqual(forms["3s_preterite"], "oyó")
        self.assertEqual(forms["1s_future"], "oiré")
        self.assertEqual(forms["gerund"], "oyendo")
        self.assertEqual(forms["past_participle"], "oído")

    def test_ver_is_monosyllabic_and_takes_no_accents(self) -> None:
        forms = conjugate("ver")
        assert forms is not None
        self.assertEqual(forms["2p_present"], "veis")
        self.assertEqual(
            [forms[f"{person}_preterite"] for person in ("1s", "2s", "3s", "1p", "2p", "3p")],
            ["vi", "viste", "vio", "vimos", "visteis", "vieron"],
        )

    def test_satisfacer_follows_hacer(self) -> None:
        forms = conjugate("satisfacer")
        assert forms is not None
        self.assertEqual(forms["1s_present"], "satisfago")
        self.assertEqual(forms["3s_preterite"], "satisfizo")
        self.assertEqual(forms["past_participle"], "satisfecho")

    def test_accented_infinitives_lose_the_accent_in_the_future(self) -> None:
        for infinitive, future in [("oír", "oiré"), ("reír", "reiré"), ("freír", "freiré")]:
            forms = conjugate(infinitive)
            assert forms is not None
            self.assertEqual(forms["1s_future"], future, infinitive)


class TestCompoundVerbs(unittest.TestCase):
    """A prefixed verb inherits its base verb's paradigm."""

    def test_base_detection(self) -> None:
        self.assertEqual(get_compound_base("obtener"), "tener")
        self.assertEqual(get_compound_base("proponer"), "poner")
        self.assertEqual(get_compound_base("prever"), "ver")
        self.assertIsNone(get_compound_base("tener"))
        self.assertIsNone(get_compound_base("hablar"))

    def test_volver_is_not_a_ver_compound(self) -> None:
        """-ver is not matched by suffix: volver and mover are not ver compounds."""
        for infinitive in ("volver", "mover", "resolver", "llover"):
            self.assertIsNone(get_compound_base(infinitive), infinitive)
        forms = conjugate("volver")
        assert forms is not None
        self.assertEqual(forms["1s_present"], "vuelvo")

    def test_tener_compounds(self) -> None:
        for infinitive, first_singular, third_singular in [
            ("obtener", "obtengo", "obtiene"),
            ("mantener", "mantengo", "mantiene"),
            ("detener", "detengo", "detiene"),
            ("sostener", "sostengo", "sostiene"),
        ]:
            forms = conjugate(infinitive)
            assert forms is not None, infinitive
            self.assertEqual(forms["1s_present"], first_singular, infinitive)
            self.assertEqual(forms["3s_present"], third_singular, infinitive)
            self.assertEqual(forms["1s_future"], infinitive[:-5] + "tendré", infinitive)

    def test_poner_and_hacer_compounds_keep_the_irregular_participle(self) -> None:
        proponer = conjugate("proponer")
        assert proponer is not None
        self.assertEqual(proponer["3s_preterite"], "propuso")
        self.assertEqual(proponer["past_participle"], "propuesto")

        deshacer = conjugate("deshacer")
        assert deshacer is not None
        self.assertEqual(deshacer["3s_preterite"], "deshizo")
        self.assertEqual(deshacer["past_participle"], "deshecho")

    def test_prefix_moves_the_accent_not_the_stress(self) -> None:
        """vio is a monosyllable; previó is not, so it takes the accent."""
        forms = conjugate("prever")
        assert forms is not None
        self.assertEqual(forms["3s_preterite"], "previó")
        self.assertEqual(forms["1s_preterite"], "preví")
        self.assertEqual(forms["1s_present"], "preveo")
        self.assertEqual(forms["2s_present"], "prevés")
        self.assertEqual(forms["past_participle"], "previsto")

    def test_traer_and_caer_compounds(self) -> None:
        atraer = conjugate("atraer")
        assert atraer is not None
        self.assertEqual(atraer["1s_present"], "atraigo")
        self.assertEqual(atraer["3s_preterite"], "atrajo")
        self.assertEqual(atraer["past_participle"], "atraído")

        recaer = conjugate("recaer")
        assert recaer is not None
        self.assertEqual(recaer["3s_preterite"], "recayó")

    def test_bendecir_keeps_a_regular_future_and_participle(self) -> None:
        forms = conjugate("bendecir")
        assert forms is not None
        self.assertEqual(forms["3s_present"], "bendice")
        self.assertEqual(forms["3s_preterite"], "bendijo")
        self.assertEqual(forms["1s_future"], "bendeciré")
        self.assertEqual(forms["past_participle"], "bendecido")
        self.assertEqual(forms["2s_imperative"], "bendice")

    def test_predecir_follows_decir_throughout(self) -> None:
        forms = conjugate("predecir")
        assert forms is not None
        self.assertEqual(forms["1s_future"], "prediré")
        self.assertEqual(forms["past_participle"], "predicho")


class TestLatinAmericanSpanish(unittest.TestCase):
    """es-419 is Spanish with the ustedes form in the 2p slot."""

    def test_variety_detection(self) -> None:
        self.assertFalse(uses_ustedes("es"))
        self.assertTrue(uses_ustedes("es-419"))
        # Presentation dialects read es-419's text, so they follow it.
        self.assertTrue(uses_ustedes("es-mx"))

    def test_regular_verb_differs_only_in_2p(self) -> None:
        peninsular = conjugate_for_dialect("hablar", "es")
        latin_american = conjugate_for_dialect("hablar", "es-419")
        assert peninsular is not None and latin_american is not None

        self.assertEqual(peninsular["2p_present"], "habláis")
        self.assertEqual(latin_american["2p_present"], "hablan")
        self.assertEqual(latin_american["2p_present"], latin_american["3p_present"])

        differing = {key for key in peninsular if peninsular[key] != latin_american.get(key)}
        self.assertTrue(all(key.startswith("2p_") for key in differing), differing)

    def test_every_tense_swaps_its_2p(self) -> None:
        forms = conjugate_for_dialect("hablar", "es-419")
        assert forms is not None
        for tense in ("present", "preterite", "imperfect", "future", "conditional"):
            self.assertEqual(forms[f"2p_{tense}"], forms[f"3p_{tense}"], tense)

    def test_irregular_verb(self) -> None:
        forms = conjugate_for_dialect("tener", "es-419")
        assert forms is not None
        self.assertEqual(
            [forms[f"{person}_present"] for person in ("1s", "2s", "3s", "1p", "2p", "3p")],
            ["tengo", "tienes", "tiene", "tenemos", "tienen", "tienen"],
        )

    def test_imperative_uses_the_ustedes_command(self) -> None:
        forms = conjugate_for_dialect("hablar", "es-419")
        assert forms is not None
        self.assertEqual(forms["2p_imperative"], "hablen")
        peninsular = conjugate_for_dialect("hablar", "es")
        assert peninsular is not None
        self.assertEqual(peninsular["2p_imperative"], "hablad")

    def test_reflexive_verb(self) -> None:
        forms = conjugate_for_dialect("levantarse", "es-419")
        assert forms is not None
        self.assertEqual(forms["2p_present"], "se levantan")
        self.assertEqual(forms["2p_imperative"], "levántense")

    def test_unknown_verb_still_declines(self) -> None:
        self.assertIsNone(conjugate_for_dialect("darse cuenta", "es-419"))


if __name__ == "__main__":
    unittest.main()
