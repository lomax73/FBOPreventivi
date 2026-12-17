import io
import shutil
import tempfile
import uuid
from datetime import date
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from .models import AllegatoPreventivo, Preventivo

TMP = tempfile.mkdtemp()


def _png():
    buf = io.BytesIO()
    Image.new('RGB', (4, 4), 'red').save(buf, 'PNG')
    return buf.getvalue()


@override_settings(ALLEGATI_ROOT=Path(TMP))
class AllegatiTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TMP, ignore_errors=True)

    def setUp(self):
        self.user = get_user_model().objects.create_user('t', password='x')
        self.preventivo = Preventivo.objects.create(numero='1_26', cliente_id=uuid.uuid4(), data=date.today())
        self.url = reverse('allegato-create', args=[self.preventivo.pk])

    def _upload(self, name, content, **extra):
        data = {'tipo': 'fornitore', 'titolo': 'Fornitore X', 'file': SimpleUploadedFile(name, content), **extra}
        return self.client.post(self.url, data)

    def test_richiede_login(self):
        r = self._upload('a.pdf', b'%PDF-1.4 x')
        self.assertEqual(r.status_code, 302)
        self.assertIn('/login/', r['Location'])
        self.assertEqual(AllegatoPreventivo.objects.count(), 0)

    def test_upload_pdf_e_immagine(self):
        self.client.force_login(self.user)
        self.assertEqual(self._upload('Offerta Rossi.pdf', b'%PDF-1.4 x').status_code, 302)
        self.assertEqual(self._upload('foto.png', _png(), tipo='appunti').status_code, 302)
        pdf, img = AllegatoPreventivo.objects.order_by('pk')
        self.assertTrue(pdf.is_pdf and img.is_immagine)
        self.assertEqual(pdf.nome_originale, 'Offerta Rossi.pdf')
        self.assertEqual(pdf.caricato_da, self.user)
        self.assertNotIn('Rossi', pdf.file.name)

    def test_rifiuta_formati_e_contenuti_non_validi(self):
        self.client.force_login(self.user)
        self.assertEqual(self._upload('x.exe', b'MZ').status_code, 200)
        self.assertEqual(self._upload('x.html', b'<script>').status_code, 200)
        self.assertEqual(self._upload('finto.pdf', b'<html>').status_code, 200)
        self.assertEqual(self._upload('finta.png', b'non immagine').status_code, 200)
        self.assertEqual(AllegatoPreventivo.objects.count(), 0)

    def test_rifiuta_file_troppo_grande(self):
        self.client.force_login(self.user)
        r = self._upload('big.pdf', b'%PDF-' + b'0' * AllegatoPreventivo.DIMENSIONE_MAX)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(AllegatoPreventivo.objects.count(), 0)

    def test_download_protetto_e_inline(self):
        self.client.force_login(self.user)
        self._upload('a.pdf', b'%PDF-1.4 x')
        a = AllegatoPreventivo.objects.get()
        url = reverse('allegato-file', args=[a.pk])
        r = self.client.get(url)
        self.assertEqual(r['Content-Type'], 'application/pdf')
        self.assertTrue(r['Content-Disposition'].startswith('inline'))
        self.assertEqual(r['X-Frame-Options'], 'SAMEORIGIN')
        self.assertEqual(b''.join(r.streaming_content), b'%PDF-1.4 x')
        r.close()
        r = self.client.get(url + '?download=1')
        self.assertTrue(r['Content-Disposition'].startswith('attachment'))
        r.close()
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 302)

    def test_elimina_rimuove_il_file_dal_disco(self):
        self.client.force_login(self.user)
        self._upload('a.pdf', b'%PDF-1.4 x')
        a = AllegatoPreventivo.objects.get()
        path = Path(a.file.path)
        self.assertTrue(path.exists())
        self.client.post(reverse('allegato-delete', args=[a.pk]))
        self.assertFalse(path.exists())

    def test_dettaglio_mostra_allegati(self):
        self.client.force_login(self.user)
        self._upload('a.pdf', b'%PDF-1.4 x')
        r = self.client.get(reverse('preventivo-detail', args=[self.preventivo.pk]))
        self.assertContains(r, 'Fornitore X')
        self.assertContains(r, 'preview-dialog')


class StatoTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('t', password='x')
        self.p = Preventivo.objects.create(numero='2_26', cliente_id=uuid.uuid4(), data=date.today())
        self.url = reverse('preventivo-cambia-stato', args=[self.p.pk])
        self.detail = reverse('preventivo-detail', args=[self.p.pk])

    def test_richiede_login(self):
        self.assertEqual(self.client.post(self.url, {'stato': 'accettato'}).status_code, 302)
        self.p.refresh_from_db()
        self.assertEqual(self.p.stato, 'bozza')

    def test_cambia_stato_e_mostra_banner(self):
        self.client.force_login(self.user)
        self.assertNotContains(self.client.get(self.detail), 'PREVENTIVO CONFERMATO')
        self.client.post(self.url, {'stato': 'accettato'})
        self.p.refresh_from_db()
        self.assertEqual(self.p.stato, 'accettato')
        self.assertContains(self.client.get(self.detail), 'PREVENTIVO CONFERMATO')

    def test_stato_non_valido_e_get_rifiutati(self):
        self.client.force_login(self.user)
        self.client.post(self.url, {'stato': 'boh'})
        self.p.refresh_from_db()
        self.assertEqual(self.p.stato, 'bozza')
        self.assertEqual(self.client.get(self.url).status_code, 405)


class SezioniConfermateTests(TestCase):
    def setUp(self):
        from decimal import Decimal
        from .models import SezionePreventivo, VoceProventivo
        self.user = get_user_model().objects.create_user('t', password='x')
        self.p = Preventivo.objects.create(numero='3_26', cliente_id=uuid.uuid4(), data=date.today())
        self.a = SezionePreventivo.objects.create(preventivo=self.p, titolo='A')
        self.b = SezionePreventivo.objects.create(preventivo=self.p, titolo='B')
        VoceProventivo.objects.create(sezione=self.a, descrizione='x', quantita=1, prezzo_unitario=Decimal('100'))
        VoceProventivo.objects.create(sezione=self.b, descrizione='y', quantita=2, prezzo_unitario=Decimal('50'))

    def test_totale_senza_conferme_e_complessivo(self):
        self.assertEqual(self.p.totale, 200)
        self.assertFalse(self.p.ha_sezioni_confermate)

    def test_totale_solo_sezioni_confermate(self):
        self.client.force_login(self.user)
        self.client.post(reverse('sezione-toggle-confermata', args=[self.b.pk]))
        p = Preventivo.objects.get(pk=self.p.pk)
        self.assertEqual(p.totale, 100)
        self.assertEqual(p.totale_complessivo, 200)
        r = self.client.get(reverse('preventivo-detail', args=[p.pk]))
        self.assertContains(r, 'Totale confermato')
        self.client.post(reverse('sezione-toggle-confermata', args=[self.b.pk]))
        self.assertEqual(Preventivo.objects.get(pk=self.p.pk).totale, 200)

    def test_toggle_richiede_login_e_post(self):
        url = reverse('sezione-toggle-confermata', args=[self.a.pk])
        self.assertEqual(self.client.post(url).status_code, 302)
        self.a.refresh_from_db()
        self.assertFalse(self.a.confermata)
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(url).status_code, 405)

    def test_excel_solo_sezioni_confermate(self):
        import openpyxl
        self.client.force_login(self.user)
        self.client.post(reverse('sezione-toggle-confermata', args=[self.b.pk]))
        r = self.client.get(reverse('preventivo-excel', args=[self.p.pk]))
        rows = list(openpyxl.load_workbook(io.BytesIO(r.content)).active.values)
        self.assertEqual([row[0] for row in rows[1:-1]], ['y'])
        self.assertEqual(rows[-1][-1], 100)


    def test_sezione_disattiva_esclusa_da_totali_excel_pdf(self):
        import openpyxl
        self.client.force_login(self.user)
        self.client.post(reverse('sezione-toggle-attiva', args=[self.b.pk]))
        p = Preventivo.objects.get(pk=self.p.pk)
        self.assertEqual(p.totale, 100)
        self.assertEqual(p.totale_complessivo, 100)
        r = self.client.get(reverse('preventivo-excel', args=[p.pk]))
        rows = list(openpyxl.load_workbook(io.BytesIO(r.content)).active.values)
        self.assertEqual([row[0] for row in rows[1:-1]], ['x'])
        pdf = self.client.get(reverse('preventivo-pdf', args=[p.pk]))
        self.assertEqual(pdf.status_code, 200)
        self.assertNotIn(b'Disattivata', pdf.content)

    def test_sezione_confermata_ma_disattiva_non_conta(self):
        self.client.force_login(self.user)
        self.client.post(reverse('sezione-toggle-confermata', args=[self.b.pk]))
        self.client.post(reverse('sezione-toggle-attiva', args=[self.b.pk]))
        p = Preventivo.objects.get(pk=self.p.pk)
        self.assertFalse(p.ha_sezioni_confermate)
        self.assertEqual(p.totale, 100)


    def test_totale_confermato_concordato(self):
        import openpyxl
        from decimal import Decimal
        self.client.force_login(self.user)
        url = reverse('sezione-totale-confermato', args=[self.b.pk])
        self.client.post(reverse('sezione-toggle-confermata', args=[self.b.pk]))
        self.client.post(url, {'totale_confermato': '90,50'})
        p = Preventivo.objects.get(pk=self.p.pk)
        self.assertEqual(p.totale, Decimal('90.50'))        # accordo, non il calcolo (100)
        self.assertEqual(p.totale_complessivo, 200)
        r = self.client.get(reverse('preventivo-excel', args=[p.pk]))
        rows = list(openpyxl.load_workbook(io.BytesIO(r.content)).active.values)
        self.assertEqual(rows[-1][-1], Decimal('90.50'))
        self.assertEqual(sum(row[-1] for row in rows[1:-1]), Decimal('90.50'))  # le righe sommano
        # svuotando il campo si torna al calcolo
        self.client.post(url, {'totale_confermato': ''})
        self.assertEqual(Preventivo.objects.get(pk=self.p.pk).totale, 100)

    def test_totale_confermato_ignorato_se_sezione_non_confermata_e_no_negativi(self):
        from decimal import Decimal
        self.client.force_login(self.user)
        url = reverse('sezione-totale-confermato', args=[self.b.pk])
        self.client.post(url, {'totale_confermato': '10'})
        self.assertEqual(Preventivo.objects.get(pk=self.p.pk).totale, 200)  # non confermata: vale il calcolo
        self.client.post(url, {'totale_confermato': '-5'})
        self.b.refresh_from_db()
        self.assertEqual(self.b.totale_confermato, Decimal('10'))
        self.client.post(url, {'totale_confermato': 'abc'})
        self.b.refresh_from_db()
        self.assertEqual(self.b.totale_confermato, Decimal('10'))


class PrezzoFornitoreTests(TestCase):
    def setUp(self):
        from decimal import Decimal
        from .models import Prodotto, SezionePreventivo, VoceProventivo
        self.user = get_user_model().objects.create_user('t', password='x')
        self.client.force_login(self.user)
        self.prodotto = Prodotto.objects.create(
            descrizione='Hub', prezzo_fornitore=Decimal('288.00'), prezzo_unitario=Decimal('388.80'),
        )
        self.p = Preventivo.objects.create(numero='4_26', cliente_id=uuid.uuid4(), data=date.today())
        self.sez = SezionePreventivo.objects.create(preventivo=self.p, titolo='S')
        self.voce = VoceProventivo.objects.create(
            sezione=self.sez, descrizione='Hub', quantita=1,
            prezzo_fornitore=Decimal('288.00'), prezzo_unitario=Decimal('388.80'),
        )

    def test_form_prodotto_ha_il_campo_e_lo_salva(self):
        from decimal import Decimal
        from .models import Prodotto
        r = self.client.get(reverse('prodotto-create'))
        self.assertContains(r, 'name="prezzo_fornitore"')
        self.client.post(reverse('prodotto-create'), {
            'descrizione': 'X', 'unita_misura': 'Cad', 'prezzo_fornitore': '10.00', 'prezzo_unitario': '13.50',
        })
        self.assertEqual(Prodotto.objects.get(descrizione='X').prezzo_fornitore, Decimal('10.00'))

    def test_prezzo_fornitore_si_propaga_nelle_copie(self):
        from decimal import Decimal
        from .models import Prodotto, VoceProventivo
        self.client.post(reverse('prodotto-duplica', args=[self.prodotto.pk]))
        self.assertEqual(Prodotto.objects.exclude(pk=self.prodotto.pk).get().prezzo_fornitore, Decimal('288.00'))
        self.client.post(reverse('voce-duplica', args=[self.voce.pk]))
        self.assertEqual(VoceProventivo.objects.exclude(pk=self.voce.pk).get().prezzo_fornitore, Decimal('288.00'))
        self.client.post(reverse('preventivo-duplica', args=[self.p.pk]))
        self.assertEqual({v.prezzo_fornitore for v in VoceProventivo.objects.exclude(sezione__preventivo=self.p).filter(sezione__preventivo__revisione='1.0')}, {Decimal('288.00')})
        self.client.post(reverse('voce-save-to-catalog', args=[self.voce.pk]))
        salvato = Prodotto.objects.filter(descrizione='Hub').exclude(pk=self.prodotto.pk).get()
        self.assertEqual(salvato.prezzo_fornitore, Decimal('288.00'))

    def test_da_catalogo_precompila_il_costo(self):
        r = self.client.get(reverse('voce-create', args=[self.sez.pk]) + f'?da_prodotto={self.prodotto.pk}')
        self.assertContains(r, 'value="288.00"')

    def test_il_costo_non_compare_in_pdf_ne_excel(self):
        import openpyxl
        r = self.client.get(reverse('preventivo-excel', args=[self.p.pk]))
        celle = [c for row in openpyxl.load_workbook(io.BytesIO(r.content)).active.values for c in row]
        self.assertNotIn(288, celle)
        self.assertIn(388.8, [float(c) for c in celle if isinstance(c, (int, float)) or hasattr(c, 'as_tuple')])
        html = self.client.get(reverse('preventivo-detail', args=[self.p.pk])).content.decode()
        self.assertIn('forn.', html)
        from django.template.loader import render_to_string
        pdf_html = render_to_string('preventivi/preventivo_pdf.html', {
            'preventivo': self.p, 'sezioni': self.p.sezioni_attive, 'logo_uri': None, 'now': date.today(),
        })
        self.assertNotIn('288', pdf_html)
        self.assertIn('388,80', pdf_html.replace('.', ','))


    def test_totali_fornitore_per_sezione_e_preventivo(self):
        from decimal import Decimal
        from .models import VoceProventivo
        VoceProventivo.objects.create(
            sezione=self.sez, descrizione='Senza costo', quantita=2, prezzo_unitario=Decimal('10'),
        )
        VoceProventivo.objects.create(
            sezione=self.sez, descrizione='Escluso', quantita=1, prezzo_unitario=Decimal('50'),
            prezzo_fornitore=Decimal('40'), escluso_da_totale=True,
        )
        p = Preventivo.objects.get(pk=self.p.pk)
        sez = p.sezioni.get()
        self.assertEqual(sez.totale_fornitore, Decimal('288'))   # l'escluso non conta, la voce senza costo vale 0
        self.assertEqual(sez.voci_senza_costo, 1)
        self.assertTrue(p.costo_incompleto)
        html = self.client.get(reverse('preventivo-detail', args=[p.pk])).content.decode()
        self.assertIn('Totale fornitore', html)
        self.assertIn('1 voce senza prezzo fornitore', html)

    def test_margine(self):
        from decimal import Decimal
        p = Preventivo.objects.get(pk=self.p.pk)
        self.assertEqual(p.totale_fornitore, Decimal('288'))
        self.assertEqual(p.margine, Decimal('100.80'))
        self.assertEqual(round(p.margine_percentuale, 2), Decimal('25.93'))
        html = self.client.get(reverse('preventivo-detail', args=[p.pk])).content.decode()
        self.assertIn('margine', html)


class PdfPrezziTests(TestCase):
    def setUp(self):
        from decimal import Decimal
        from django.template.loader import render_to_string
        from .models import SezionePreventivo, VoceProventivo
        self.render = render_to_string
        self.user = get_user_model().objects.create_user('t', password='x')
        self.client.force_login(self.user)
        self.p = Preventivo.objects.create(numero='5_26', cliente_id=uuid.uuid4(), data=date.today())
        sez = SezionePreventivo.objects.create(preventivo=self.p, titolo='S')
        VoceProventivo.objects.create(sezione=sez, descrizione='Alfa', quantita=2, prezzo_unitario=Decimal('111.11'))
        VoceProventivo.objects.create(
            sezione=sez, descrizione='Beta', quantita=1, prezzo_unitario=Decimal('77.77'), escluso_da_totale=True,
        )

    def _html(self, mostra):
        sezioni = self.p.sezioni_attive
        for sezione in sezioni:
            sezione.pdf_prezzi = sezione.pdf_totale = mostra
        return self.render('preventivi/preventivo_pdf.html', {
            'preventivo': self.p, 'sezioni': sezioni, 'mostra_prezzi': mostra,
            'logo_uri': None, 'now': date.today(),
        })

    def test_con_prezzi(self):
        html = self._html(True)
        self.assertIn('111,11', html.replace('.', ','))
        self.assertIn('Totale sezione', html)
        self.assertIn('222,22', html.replace('.', ','))

    def test_solo_totale_nasconde_prezzi_di_voci_e_sezioni_ma_non_il_totale(self):
        html = self._html(False).replace('.', ',')
        self.assertNotIn('111,11', html)
        self.assertNotIn('77,77', html)
        self.assertNotIn('Totale sezione', html)
        self.assertIn('Alfa', html)
        self.assertIn('Escluso dal totale', html)
        self.assertIn('Totale: &euro; 222,22', html)

    def test_view_parametro_e_nome_file(self):
        r = self.client.get(reverse('preventivo-pdf', args=[self.p.pk]) + '?prezzi=totale')
        self.assertEqual(r.status_code, 200)
        self.assertIn('solo-totale', r['Content-Disposition'])
        r = self.client.get(reverse('preventivo-pdf', args=[self.p.pk]))
        self.assertNotIn('solo-totale', r['Content-Disposition'])

    def test_pulsante_nel_dettaglio(self):
        html = self.client.get(reverse('preventivo-detail', args=[self.p.pk])).content.decode()
        self.assertIn('PDF solo totale', html)


class PdfPrezziPerSezioneTests(TestCase):
    def setUp(self):
        from decimal import Decimal
        from .models import SezionePreventivo, VoceProventivo
        self.user = get_user_model().objects.create_user('t', password='x')
        self.client.force_login(self.user)
        self.p = Preventivo.objects.create(numero='6_26', cliente_id=uuid.uuid4(), data=date.today())
        self.a = SezionePreventivo.objects.create(preventivo=self.p, titolo='Aaa')
        self.b = SezionePreventivo.objects.create(preventivo=self.p, titolo='Bbb')
        VoceProventivo.objects.create(sezione=self.a, descrizione='VoceA', quantita=1, prezzo_unitario=Decimal('111.11'))
        VoceProventivo.objects.create(sezione=self.b, descrizione='VoceB', quantita=1, prezzo_unitario=Decimal('222.22'))

    def _pdf_html(self, query=''):
        from unittest import mock
        import preventivi.views as views
        catturato = {}
        def finto_render(template, ctx, *a, **k):
            catturato['html'] = render_to_string_originale(template, ctx, *a, **k)
            return catturato['html']
        render_to_string_originale = views.render_to_string
        with mock.patch.object(views, 'render_to_string', finto_render):
            r = self.client.get(reverse('preventivo-pdf', args=[self.p.pk]) + query)
        self.assertEqual(r.status_code, 200)
        return catturato['html'].replace('.', ',')

    def test_default_prezzi_ovunque(self):
        html = self._pdf_html()
        self.assertIn('111,11', html)
        self.assertIn('222,22', html)

    def test_sezione_senza_prezzi_voci_mostra_solo_totale_sezione(self):
        self.client.post(reverse('sezione-toggle-prezzi-pdf', args=[self.b.pk]))
        self.b.refresh_from_db()
        self.assertFalse(self.b.prezzi_in_pdf)
        html = self._pdf_html()
        self.assertIn('VoceB', html)
        self.assertIn('Totale sezione: &euro; 222,22', html)   # il totale della sezione c\'è
        self.assertEqual(html.count('222,22'), 1)               # ...ma non il prezzo della riga: compare solo nel totale di sezione
        self.assertIn('Totale sezione: &euro; 111,11', html)
        self.assertGreaterEqual(html.count('111,11'), 3)        # sezione A: riga prezzo, riga totale, totale sezione

    def test_solo_totale_globale_prevale(self):
        self.client.post(reverse('sezione-toggle-prezzi-pdf', args=[self.b.pk]))
        html = self._pdf_html('?prezzi=totale')
        self.assertNotIn('111,11', html.replace('Totale: &euro; 333,33', ''))
        self.assertNotIn('Totale sezione', html)
        self.assertIn('Totale: &euro; 333,33', html)

    def test_toggle_richiede_post_e_login(self):
        url = reverse('sezione-toggle-prezzi-pdf', args=[self.a.pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.client.logout()
        self.assertEqual(self.client.post(url).status_code, 302)


class NumerazioneEVersioniTests(TestCase):
    def setUp(self):
        from decimal import Decimal
        from .models import SezionePreventivo, VoceProventivo
        self.user = get_user_model().objects.create_user('t', password='x')
        self.client.force_login(self.user)
        self.cliente = uuid.uuid4()
        self.p = Preventivo.objects.create(numero='1053-26', cliente_id=self.cliente, data=date.today())
        sez = SezionePreventivo.objects.create(preventivo=self.p, titolo='S')
        VoceProventivo.objects.create(sezione=sez, descrizione='x', quantita=1, prezzo_unitario=Decimal('10'))

    def test_codice_anno_e_prossimo_numero(self):
        from .models import codice_anno, prossimo_numero_preventivo
        self.assertEqual(codice_anno(2009), '09')
        self.assertEqual(codice_anno(2026), '26')
        self.assertEqual(prossimo_numero_preventivo(2026), '1054-26')
        self.assertEqual(prossimo_numero_preventivo(2027), '1054-27')   # il progressivo non riparte

    def test_numeri_vecchi_in_formato_libero_non_rompono_il_progressivo(self):
        from .models import prossimo_numero_preventivo
        Preventivo.objects.create(numero='33_7_02', cliente_id=self.cliente, data=date.today())
        Preventivo.objects.create(numero='1052_26', cliente_id=self.cliente, data=date.today())
        self.assertEqual(prossimo_numero_preventivo(2026), '1054-26')

    def test_primo_numero_parte_da_1053(self):
        from .models import prossimo_numero_preventivo
        Preventivo.objects.all().delete()
        self.assertEqual(prossimo_numero_preventivo(2026), '1053-26')

    def test_nuovo_preventivo_prende_il_numero_automatico_e_ignora_quello_postato(self):
        from unittest import mock
        from . import forms
        clienti = [{'id': str(self.cliente), 'ragione_sociale': 'ACME'}]
        with mock.patch.object(forms.portal_client, 'list_clienti', return_value=clienti):
            r = self.client.get(reverse('preventivo-create'))
            self.assertContains(r, '1054-')
            self.client.post(reverse('preventivo-create'), {
                'numero': 'FURBO', 'revisione': '1.0', 'data': '2026-12-17', 'cliente': str(self.cliente),
                'oggetto_titolo': 'Offerta', 'stato': 'bozza',
            })
        nuovo = Preventivo.objects.exclude(pk=self.p.pk).get()
        self.assertEqual(nuovo.numero, '1054-26')

    def test_numero_non_modificabile_in_modifica(self):
        from unittest import mock
        from . import forms
        clienti = [{'id': str(self.cliente), 'ragione_sociale': 'ACME'}]
        with mock.patch.object(forms.portal_client, 'list_clienti', return_value=clienti):
            self.client.post(reverse('preventivo-update', args=[self.p.pk]), {
                'numero': 'HACK', 'revisione': '1.0', 'data': '2026-12-17', 'cliente': str(self.cliente),
                'oggetto_titolo': 'Offerta', 'stato': 'inviato',
            })
        self.p.refresh_from_db()
        self.assertEqual((self.p.numero, self.p.stato), ('1053-26', 'inviato'))

    def test_nuova_versione_stesso_numero_revisione_successiva(self):
        r = self.client.post(reverse('preventivo-nuova-versione', args=[self.p.pk]))
        v2 = Preventivo.objects.exclude(pk=self.p.pk).get()
        self.assertRedirects(r, reverse('preventivo-detail', args=[v2.pk]))
        self.assertEqual((v2.numero, v2.revisione, v2.stato), ('1053-26', '2.0', 'bozza'))
        self.assertEqual(v2.sezioni.get().voci.count(), 1)
        self.client.post(reverse('preventivo-nuova-versione', args=[v2.pk]))
        self.assertEqual(sorted(self.p.versioni.values_list('revisione', flat=True)), ['1.0', '2.0', '3.0'])

    def test_prossima_revisione_con_formati_vecchi(self):
        self.p.revisione = 'rev2'
        self.p.save()
        self.assertEqual(self.p.prossima_revisione(), '3.0')

    def test_versioni_non_si_mescolano_tra_clienti_con_stesso_numero_vecchio(self):
        a = Preventivo.objects.create(numero='26_7_02', revisione='1.0', cliente_id=uuid.uuid4(), data=date.today())
        Preventivo.objects.create(numero='26_7_02', revisione='2.0', cliente_id=a.cliente_id, data=date.today())
        Preventivo.objects.create(numero='26_7_02', revisione='1.1', cliente_id=uuid.uuid4(), data=date.today())
        self.assertEqual(a.versioni.count(), 2)

    def test_duplica_crea_preventivo_nuovo_con_numero_nuovo(self):
        self.client.post(reverse('preventivo-duplica', args=[self.p.pk]))
        copia = Preventivo.objects.exclude(pk=self.p.pk).get()
        self.assertEqual((copia.numero, copia.revisione), ('1054-26', '1.0'))
        self.assertEqual(copia.versioni.count(), 1)

    def test_azioni_solo_post_e_login(self):
        for nome in ('preventivo-nuova-versione', 'preventivo-duplica'):
            self.assertEqual(self.client.get(reverse(nome, args=[self.p.pk])).status_code, 405)
        self.client.logout()
        self.assertEqual(self.client.post(reverse('preventivo-nuova-versione', args=[self.p.pk])).status_code, 302)

    def test_dettaglio_mostra_elenco_versioni(self):
        self.client.post(reverse('preventivo-nuova-versione', args=[self.p.pk]))
        html = self.client.get(reverse('preventivo-detail', args=[self.p.pk])).content.decode()
        self.assertIn('Versioni del preventivo 1053-26', html)
        self.assertIn('2.0', html)


class MenuCatalogoTests(TestCase):
    def test_menu_da_catalogo_raggruppato_per_categoria(self):
        from decimal import Decimal
        from .models import CategoriaProdotto, Prodotto
        user = get_user_model().objects.create_user('t', password='x')
        self.client.force_login(user)
        reti = CategoriaProdotto.objects.create(nome='Reti', ordine=2)
        cam = CategoriaProdotto.objects.create(nome='Telecamere', ordine=1)
        Prodotto.objects.create(descrizione='Switch', categoria=reti, prezzo_unitario=Decimal('1'))
        Prodotto.objects.create(descrizione='Zeta cam', categoria=cam, prezzo_unitario=Decimal('1'))
        Prodotto.objects.create(descrizione='Alfa cam', categoria=cam, prezzo_unitario=Decimal('1'))
        Prodotto.objects.create(descrizione='Cavo', prezzo_unitario=Decimal('1'))
        p = Preventivo.objects.create(numero='7_26', cliente_id=uuid.uuid4(), data=date.today())
        from .models import SezionePreventivo
        SezionePreventivo.objects.create(preventivo=p, titolo='S')   # il menu sta dentro la sezione
        html = self.client.get(reverse('preventivo-detail', args=[p.pk])).content.decode()
        ordine = [html.index(x) for x in ('label="Telecamere"', 'Alfa cam', 'Zeta cam', 'label="Reti"', 'Switch', 'label="Senza categoria"', 'Cavo')]
        self.assertEqual(ordine, sorted(ordine))


class DashboardTests(TestCase):
    def setUp(self):
        from decimal import Decimal
        from .models import SezionePreventivo, VoceProventivo
        self.user = get_user_model().objects.create_user('t', password='x')
        self.client.force_login(self.user)
        cliente = uuid.uuid4()

        def crea(numero, stato, prezzo, costo=None, rev='1.0'):
            p = Preventivo.objects.create(numero=numero, revisione=rev, cliente_id=cliente, data=date.today(), stato=stato)
            sez = SezionePreventivo.objects.create(preventivo=p, titolo='S')
            VoceProventivo.objects.create(sezione=sez, descrizione='x', quantita=1,
                                          prezzo_unitario=Decimal(prezzo), prezzo_fornitore=costo and Decimal(costo))
            return p
        crea('1053-26', 'accettato', '1000', '600')
        crea('1054-26', 'inviato', '500')
        crea('1055-26', 'rifiutato', '300')
        crea('1056-26', 'bozza', '200')
        crea('1057-26', 'bozza', '9999', rev='1.0')
        crea('1057-26', 'accettato', '100', rev='2.0')   # ultima versione: conta questa, non la 1.0

    def test_dashboard_conta_solo_ultime_versioni(self):
        r = self.client.get(reverse('dashboard'))
        self.assertEqual(r.status_code, 200)
        ctx = r.context
        per = {s['valore']: s for s in ctx['stati']}
        self.assertEqual(per['accettato']['quanti'], 2)
        self.assertEqual(per['accettato']['totale'], 1100)
        self.assertEqual(per['inviato']['totale'], 500)
        self.assertEqual(per['bozza']['totale'], 200)          # la bozza da 9999 è sostituita dalla v2
        self.assertEqual(ctx['pratiche_totali'], 5)
        self.assertEqual(ctx['versioni_totali'], 6)
        self.assertEqual(ctx['tasso_accettazione'], 67)        # 2 accettati su 3 chiusi
        self.assertEqual(ctx['margine'], 400)                  # solo l'accettato con costo completo
        self.assertEqual(ctx['margine_su'], 1)

    def test_dashboard_da_seguire_e_login(self):
        from datetime import timedelta
        from django.utils import timezone
        Preventivo.objects.filter(numero='1054-26').update(aggiornato_il=timezone.now() - timedelta(days=20))
        r = self.client.get(reverse('dashboard'))
        self.assertEqual([p.numero for p in r.context['da_seguire']], ['1054-26'])
        self.assertEqual(r.context['da_seguire'][0].giorni_fermo, 20)
        self.assertContains(r, 'Da seguire')
        self.client.logout()
        self.assertEqual(self.client.get(reverse('dashboard')).status_code, 302)

    def test_dashboard_vuota_non_si_rompe(self):
        Preventivo.objects.all().delete()
        r = self.client.get(reverse('dashboard'))
        self.assertEqual(r.status_code, 200)
        self.assertIsNone(r.context['tasso_accettazione'])


    def test_torte_per_progetto(self):
        Preventivo.objects.filter(numero='1053-26').update(progetto='Alfa')
        Preventivo.objects.filter(numero='1054-26').update(progetto='Alfa')
        Preventivo.objects.filter(numero='1055-26').update(progetto='Alfa')
        r = self.client.get(reverse('dashboard'))
        torte = {t['nome']: t for t in r.context['torte']}
        alfa = torte['Alfa']
        self.assertEqual((alfa['n'], alfa['accettati'], alfa['rifiutati'], alfa['aperti']), (3, 1, 1, 1))
        self.assertEqual(alfa['valore_accettato'], 1000)
        self.assertEqual(alfa['totale'], 1800)
        self.assertEqual(alfa['p_acc'], 33.33)
        self.assertEqual(alfa['p_acc_rif'], 66.67)
        senza = torte['Senza progetto']          # 1056 bozza + 1057 (ultima versione accettata)
        self.assertEqual((senza['n'], senza['accettati']), (2, 1))
        html = r.content.decode()
        self.assertIn('conic-gradient(#16a34a 0 33.33%, #ef4444 33.33% 66.67%, #e2e8f0 66.67% 100%)', html)
        self.assertIn('1 accettato su 3', html)
