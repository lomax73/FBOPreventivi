from dataclasses import dataclass
from decimal import Decimal
from io import BytesIO
from pathlib import Path

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.files.base import ContentFile
from django.db import IntegrityError, transaction
from django.db.models import F
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.utils.text import slugify
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.http import require_POST
from django.views.generic import CreateView, DeleteView, DetailView, ListView, UpdateView
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font
from weasyprint import HTML

from . import portal_client
from .forms import AllegatoPreventivoForm, CategoriaProdottoForm, PreventivoForm, SezioneTotaleConfermatoForm, ProdottoForm, SezionePreventivoForm, VoceProventivoForm
from .models import prossimo_numero_preventivo, AllegatoPreventivo, CategoriaProdotto, Preventivo, Prodotto, SezionePreventivo, VoceProventivo


@dataclass
class ClienteInfo:
    """Dati del cliente risolti dall'anagrafica condivisa nel Portale,
    con gli stessi nomi di campo usati nei template quando qui c'era
    ancora un modello Cliente locale."""

    id: str = ''
    ragione_sociale: str = 'Cliente non disponibile'
    indirizzo: str = ''
    cap: str = ''
    citta: str = ''
    provincia: str = ''
    piva: str = ''
    email: str = ''
    telefono: str = ''
    note: str = ''

    def __str__(self):
        return self.ragione_sociale


def _attach_clienti(preventivi):
    """Risolve cliente_id -> dati cliente per una lista di preventivi con
    UNA sola chiamata al Portale (non una per riga). Se il Portale non
    risponde o il cliente non esiste più, ogni preventivo riceve comunque
    un ClienteInfo di fallback invece di far fallire la pagina."""
    preventivi = list(preventivi)
    try:
        by_id = {c['id']: c for c in portal_client.list_clienti()}
    except portal_client.PortalUnavailableError:
        by_id = {}
    for preventivo in preventivi:
        dati = by_id.get(str(preventivo.cliente_id))
        preventivo.cliente = ClienteInfo(**dati) if dati else ClienteInfo()
    return preventivi


class ProdottoListView(LoginRequiredMixin, ListView):
    model = Prodotto
    template_name = 'preventivi/prodotto_list.html'
    context_object_name = 'prodotti'
    queryset = Prodotto.objects.select_related('categoria')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        gruppi = {}
        senza_categoria = []
        for prodotto in context['prodotti']:
            if prodotto.categoria:
                gruppi.setdefault(prodotto.categoria, []).append(prodotto)
            else:
                senza_categoria.append(prodotto)
        gruppi_lista = [
            {'categoria': categoria, 'prodotti': prodotti}
            for categoria, prodotti in sorted(gruppi.items(), key=lambda g: (g[0].ordine, g[0].nome))
        ]
        if senza_categoria:
            gruppi_lista.append({'categoria': None, 'prodotti': senza_categoria})
        context['gruppi'] = gruppi_lista
        return context


class ProdottoCreateView(LoginRequiredMixin, CreateView):
    model = Prodotto
    form_class = ProdottoForm
    template_name = 'preventivi/prodotto_form.html'
    success_url = reverse_lazy('prodotto-list')


class ProdottoUpdateView(LoginRequiredMixin, UpdateView):
    model = Prodotto
    form_class = ProdottoForm
    template_name = 'preventivi/prodotto_form.html'
    success_url = reverse_lazy('prodotto-list')


class ProdottoDeleteView(LoginRequiredMixin, DeleteView):
    model = Prodotto
    template_name = 'preventivi/prodotto_confirm_delete.html'
    success_url = reverse_lazy('prodotto-list')


@login_required
def prodotto_duplica(request, pk):
    originale = get_object_or_404(Prodotto, pk=pk)
    if request.method != 'POST':
        return redirect('prodotto-list')

    copia = Prodotto(
        categoria=originale.categoria,
        descrizione=f'{originale.descrizione}_Copia',
        marca=originale.marca,
        specifiche=originale.specifiche,
        unita_misura=originale.unita_misura,
        prezzo_fornitore=originale.prezzo_fornitore,
        prezzo_unitario=originale.prezzo_unitario,
        note=originale.note,
    )
    if originale.immagine:
        copia.immagine.save(
            Path(originale.immagine.name).name, ContentFile(originale.immagine.read()), save=False,
        )
    copia.save()

    messages.success(request, f'"{originale.descrizione}" duplicato nel catalogo.')
    return redirect('prodotto-list')


class ImpostazioniView(LoginRequiredMixin, ListView):
    model = CategoriaProdotto
    template_name = 'preventivi/impostazioni.html'
    context_object_name = 'categorie'


class CategoriaProdottoCreateView(LoginRequiredMixin, CreateView):
    model = CategoriaProdotto
    form_class = CategoriaProdottoForm
    template_name = 'preventivi/categoria_form.html'
    success_url = reverse_lazy('impostazioni')


class CategoriaProdottoUpdateView(LoginRequiredMixin, UpdateView):
    model = CategoriaProdotto
    form_class = CategoriaProdottoForm
    template_name = 'preventivi/categoria_form.html'
    success_url = reverse_lazy('impostazioni')


class CategoriaProdottoDeleteView(LoginRequiredMixin, DeleteView):
    model = CategoriaProdotto
    template_name = 'preventivi/categoria_confirm_delete.html'
    success_url = reverse_lazy('impostazioni')


class PreventivoListView(LoginRequiredMixin, ListView):
    model = Preventivo
    template_name = 'preventivi/quote_list.html'
    context_object_name = 'preventivi'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        preventivi = _attach_clienti(context['preventivi'])
        context['preventivi'] = preventivi

        gruppi = {}
        senza_progetto = []
        for preventivo in preventivi:
            if preventivo.progetto:
                gruppi.setdefault(preventivo.progetto, []).append(preventivo)
            else:
                senza_progetto.append(preventivo)
        context['gruppi'] = [
            {'progetto': progetto, 'preventivi': elenco}
            for progetto, elenco in sorted(gruppi.items(), key=lambda g: g[0].lower())
        ]
        context['senza_progetto'] = senza_progetto
        return context


class PreventivoCreateView(LoginRequiredMixin, CreateView):
    model = Preventivo
    form_class = PreventivoForm
    template_name = 'preventivi/preventivo_form.html'

    def form_valid(self, form):
        form.instance.creato_da = self.request.user
        return super().form_valid(form)


class PreventivoUpdateView(LoginRequiredMixin, UpdateView):
    model = Preventivo
    form_class = PreventivoForm
    template_name = 'preventivi/preventivo_form.html'


class PreventivoDeleteView(LoginRequiredMixin, DeleteView):
    model = Preventivo
    template_name = 'preventivi/preventivo_confirm_delete.html'
    success_url = reverse_lazy('quote-list')


class PreventivoDetailView(LoginRequiredMixin, DetailView):
    model = Preventivo
    template_name = 'preventivi/preventivo_detail.html'
    context_object_name = 'preventivo'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['sezioni'] = self.object.sezioni.prefetch_related('voci')
        context['allegati'] = self.object.allegati.all()
        context['stati'] = Preventivo.Stato.choices
        context['allegato_form'] = AllegatoPreventivoForm()
        prodotti = Prodotto.objects.select_related('categoria')  # ordinati per categoria, poi descrizione
        context['prodotti_catalogo'] = prodotti
        gruppi = {}
        for prodotto in prodotti:
            nome = prodotto.categoria.nome if prodotto.categoria else 'Senza categoria'
            gruppi.setdefault(nome, []).append(prodotto)
        senza = gruppi.pop('Senza categoria', None)
        context['prodotti_per_categoria'] = list(gruppi.items()) + ([('Senza categoria', senza)] if senza else [])
        context['versioni'] = list(self.object.versioni.prefetch_related('sezioni__voci'))
        _attach_clienti([self.object])
        return context


class SezionePreventivoCreateView(LoginRequiredMixin, CreateView):
    model = SezionePreventivo
    form_class = SezionePreventivoForm
    template_name = 'preventivi/sezione_form.html'

    def get_preventivo(self):
        return get_object_or_404(Preventivo, pk=self.kwargs['preventivo_pk'])

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['preventivo'] = self.get_preventivo()
        return context

    def form_valid(self, form):
        form.instance.preventivo = self.get_preventivo()
        return super().form_valid(form)

    def get_success_url(self):
        return reverse('preventivo-detail', args=[self.object.preventivo_id])


class SezionePreventivoUpdateView(LoginRequiredMixin, UpdateView):
    model = SezionePreventivo
    form_class = SezionePreventivoForm
    template_name = 'preventivi/sezione_form.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['preventivo'] = self.object.preventivo
        return context

    def get_success_url(self):
        return reverse('preventivo-detail', args=[self.object.preventivo_id])


class SezionePreventivoDeleteView(LoginRequiredMixin, DeleteView):
    model = SezionePreventivo
    template_name = 'preventivi/sezione_confirm_delete.html'

    def get_success_url(self):
        return reverse('preventivo-detail', args=[self.object.preventivo_id])


class VoceProventivoCreateView(LoginRequiredMixin, CreateView):
    model = VoceProventivo
    form_class = VoceProventivoForm
    template_name = 'preventivi/voce_form.html'

    def get_sezione(self):
        return get_object_or_404(SezionePreventivo, pk=self.kwargs['sezione_pk'])

    def get_prodotto(self):
        prodotto_pk = self.request.POST.get('prodotto_pk') or self.request.GET.get('da_prodotto')
        return Prodotto.objects.filter(pk=prodotto_pk).first() if prodotto_pk else None

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['sezione'] = self.get_sezione()
        context['prodotto_pk'] = self.request.GET.get('da_prodotto', '')
        return context

    def get_initial(self):
        initial = super().get_initial()
        prodotto = self.get_prodotto()
        if prodotto:
            initial.update(
                descrizione=prodotto.descrizione, marca=prodotto.marca, specifiche=prodotto.specifiche,
                unita_misura=prodotto.unita_misura, prezzo_fornitore=prodotto.prezzo_fornitore,
                prezzo_unitario=prodotto.prezzo_unitario, note=prodotto.note,
            )
        return initial

    def form_valid(self, form):
        form.instance.sezione = self.get_sezione()
        prodotto = self.get_prodotto()
        if prodotto:
            form.instance.prodotto = prodotto
            if prodotto.immagine and not form.instance.immagine:
                form.instance.immagine.save(
                    Path(prodotto.immagine.name).name, ContentFile(prodotto.immagine.read()), save=False,
                )
        return super().form_valid(form)

    def get_success_url(self):
        return reverse('preventivo-detail', args=[self.object.sezione.preventivo_id])


class VoceProventivoUpdateView(LoginRequiredMixin, UpdateView):
    model = VoceProventivo
    form_class = VoceProventivoForm
    template_name = 'preventivi/voce_form.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['sezione'] = self.object.sezione
        return context

    def get_success_url(self):
        return reverse('preventivo-detail', args=[self.object.sezione.preventivo_id])


class VoceProventivoDeleteView(LoginRequiredMixin, DeleteView):
    model = VoceProventivo
    template_name = 'preventivi/voce_confirm_delete.html'

    def get_success_url(self):
        return reverse('preventivo-detail', args=[self.object.sezione.preventivo_id])


@login_required
def voce_duplica(request, pk):
    originale = get_object_or_404(VoceProventivo, pk=pk)
    if request.method != 'POST':
        return redirect('preventivo-detail', pk=originale.sezione.preventivo_id)

    sezione = originale.sezione
    sezione.voci.filter(ordine__gt=originale.ordine).update(ordine=F('ordine') + 1)

    copia = VoceProventivo(
        sezione=sezione,
        prodotto=originale.prodotto,
        ordine=originale.ordine + 1,
        descrizione=f'{originale.descrizione}_Copia',
        marca=originale.marca,
        specifiche=originale.specifiche,
        quantita=originale.quantita,
        unita_misura=originale.unita_misura,
        prezzo_fornitore=originale.prezzo_fornitore,
        prezzo_unitario=originale.prezzo_unitario,
        prezzo_scontato=originale.prezzo_scontato,
        note=originale.note,
        escluso_da_totale=originale.escluso_da_totale,
        in_evidenza=originale.in_evidenza,
    )
    if originale.immagine:
        copia.immagine.save(
            Path(originale.immagine.name).name, ContentFile(originale.immagine.read()), save=False,
        )
    copia.save()

    messages.success(request, f'"{originale.descrizione}" duplicata.')
    return redirect('preventivo-detail', pk=sezione.preventivo_id)


@login_required
@require_POST
def sezione_toggle_prezzi_pdf(request, pk):
    sezione = get_object_or_404(SezionePreventivo, pk=pk)
    sezione.prezzi_in_pdf = not sezione.prezzi_in_pdf
    sezione.save(update_fields=['prezzi_in_pdf'])
    return redirect(reverse('preventivo-detail', args=[sezione.preventivo_id]) + f'#sezione-{sezione.pk}')


@login_required
@require_POST
def sezione_toggle_attiva(request, pk):
    sezione = get_object_or_404(SezionePreventivo, pk=pk)
    sezione.attiva = not sezione.attiva
    sezione.save(update_fields=['attiva'])
    return redirect(reverse('preventivo-detail', args=[sezione.preventivo_id]) + f'#sezione-{sezione.pk}')


@login_required
@require_POST
def sezione_set_totale_confermato(request, pk):
    sezione = get_object_or_404(SezionePreventivo, pk=pk)
    form = SezioneTotaleConfermatoForm(request.POST, instance=sezione)
    if form.is_valid():
        form.save()
        messages.success(request, 'Totale confermato aggiornato.' if sezione.totale_confermato is not None else 'Totale confermato rimosso: vale il calcolo.')
    else:
        messages.error(request, 'Importo non valido: ' + ' '.join(form.errors['totale_confermato']))
    return redirect(reverse('preventivo-detail', args=[sezione.preventivo_id]) + f'#sezione-{sezione.pk}')


@login_required
@require_POST
def sezione_toggle_confermata(request, pk):
    sezione = get_object_or_404(SezionePreventivo, pk=pk)
    sezione.confermata = not sezione.confermata
    sezione.save(update_fields=['confermata'])
    return redirect(reverse('preventivo-detail', args=[sezione.preventivo_id]) + f'#sezione-{sezione.pk}')


@login_required
def voce_toggle_evidenza(request, pk):
    voce = get_object_or_404(VoceProventivo, pk=pk)
    if request.method != 'POST':
        return redirect('preventivo-detail', pk=voce.sezione.preventivo_id)

    voce.in_evidenza = not voce.in_evidenza
    voce.save(update_fields=['in_evidenza'])
    return redirect('preventivo-detail', pk=voce.sezione.preventivo_id)


@login_required
def voce_save_to_catalog(request, pk):
    voce = get_object_or_404(VoceProventivo, pk=pk)
    if request.method == 'POST':
        categoria_pk = request.POST.get('categoria') or None
        prodotto = Prodotto.objects.create(
            categoria_id=categoria_pk,
            descrizione=voce.descrizione, marca=voce.marca, specifiche=voce.specifiche,
            unita_misura=voce.unita_misura, prezzo_fornitore=voce.prezzo_fornitore,
            prezzo_unitario=voce.prezzo_unitario, note=voce.note,
        )
        if voce.immagine:
            prodotto.immagine.save(
                Path(voce.immagine.name).name, ContentFile(voce.immagine.read()), save=True,
            )
        voce.prodotto = prodotto
        voce.save(update_fields=['prodotto'])
        messages.success(request, f'"{voce.descrizione}" salvata nel catalogo prodotti.')
        return redirect('preventivo-detail', pk=voce.sezione.preventivo_id)
    categorie = CategoriaProdotto.objects.all()
    return render(request, 'preventivi/voce_save_to_catalog_confirm.html', {'voce': voce, 'categorie': categorie})


def _clona_preventivo(originale, utente, numero, revisione):
    """Copia un preventivo con sezioni e voci (immagini comprese) sotto il
    numero/revisione indicati. Parte sempre come bozza con la data di oggi."""
    copia = Preventivo.objects.create(
        numero=numero,
        revisione=revisione,
        descrizione_interna=originale.descrizione_interna,
        progetto=originale.progetto,
        cliente_id=originale.cliente_id,
        data=timezone.localdate(),
        oggetto_titolo=originale.oggetto_titolo,
        oggetto_righe=originale.oggetto_righe,
        condizioni_fornitura=originale.condizioni_fornitura,
        creato_da=utente,
    )

    for sezione in originale.sezioni.prefetch_related('voci'):
        nuova_sezione = SezionePreventivo.objects.create(
            preventivo=copia, titolo=sezione.titolo, ordine=sezione.ordine, attiva=sezione.attiva,
            prezzi_in_pdf=sezione.prezzi_in_pdf,
        )
        for voce in sezione.voci.all():
            nuova_voce = VoceProventivo(
                sezione=nuova_sezione,
                prodotto=voce.prodotto,
                ordine=voce.ordine,
                descrizione=voce.descrizione,
                marca=voce.marca,
                specifiche=voce.specifiche,
                quantita=voce.quantita,
                unita_misura=voce.unita_misura,
                prezzo_fornitore=voce.prezzo_fornitore,
                prezzo_unitario=voce.prezzo_unitario,
                prezzo_scontato=voce.prezzo_scontato,
                note=voce.note,
                escluso_da_totale=voce.escluso_da_totale,
                in_evidenza=voce.in_evidenza,
            )
            if voce.immagine:
                nuova_voce.immagine.save(
                    Path(voce.immagine.name).name, ContentFile(voce.immagine.read()), save=False,
                )
            nuova_voce.save()
    return copia


@login_required
@require_POST
def preventivo_duplica(request, pk):
    """Duplica come preventivo NUOVO e indipendente: numero nuovo, revisione 1.0."""
    originale = get_object_or_404(Preventivo, pk=pk)
    for tentativo in range(5):
        try:
            with transaction.atomic():
                copia = _clona_preventivo(originale, request.user, prossimo_numero_preventivo(), '1.0')
            break
        except IntegrityError:
            if tentativo == 4:
                raise
    messages.success(request, f'Preventivo duplicato come nuovo: {copia.numero}.')
    return redirect('preventivo-update', pk=copia.pk)


@login_required
@require_POST
def preventivo_nuova_versione(request, pk):
    """Nuova versione dello STESSO preventivo: stesso numero, revisione successiva."""
    originale = get_object_or_404(Preventivo, pk=pk)
    copia = _clona_preventivo(originale, request.user, originale.numero, originale.prossima_revisione())
    messages.success(request, f'Creata la versione {copia.revisione} del preventivo {copia.numero}.')
    return redirect('preventivo-detail', pk=copia.pk)


@login_required
@require_POST
def preventivo_cambia_stato(request, pk):
    preventivo = get_object_or_404(Preventivo, pk=pk)
    stato = request.POST.get('stato')
    if stato in Preventivo.Stato.values:
        preventivo.stato = stato
        preventivo.save(update_fields=['stato', 'aggiornato_il'])
        messages.success(request, f'Stato aggiornato: {preventivo.get_stato_display()}.')
    else:
        messages.error(request, 'Stato non valido.')
    return redirect('preventivo-detail', pk=preventivo.pk)


@login_required
def preventivo_pdf(request, pk):
    preventivo = get_object_or_404(
        Preventivo.objects.prefetch_related('sezioni__voci'), pk=pk,
    )
    _attach_clienti([preventivo])
    # ?prezzi=totale → nel PDF solo il totale del preventivo, senza i prezzi delle singole voci
    mostra_prezzi = request.GET.get('prezzi') != 'totale'
    sezioni_pdf = preventivo.sezioni_attive
    for sezione in sezioni_pdf:
        # prezzi delle voci: solo se non è "solo totale" e la sezione non li nasconde;
        # il totale di sezione compare in entrambi i casi, tranne che in "solo totale".
        sezione.pdf_prezzi = mostra_prezzi and sezione.prezzi_in_pdf
        sezione.pdf_totale = mostra_prezzi
    logo_path = Path(__file__).resolve().parent.parent / 'static' / 'img' / 'logo.svg'
    logo_uri = logo_path.as_uri() if logo_path.exists() else None
    html_string = render_to_string('preventivi/preventivo_pdf.html', {
        'preventivo': preventivo,
        'sezioni': sezioni_pdf,
        'mostra_prezzi': mostra_prezzi,
        'logo_uri': logo_uri,
        'now': timezone.localtime(),
    })
    pdf_bytes = HTML(string=html_string, base_url=request.build_absolute_uri('/')).write_pdf()

    response = HttpResponse(pdf_bytes, content_type='application/pdf')
    filename = f'preventivo-{slugify(preventivo.numero)}-rev{slugify(preventivo.revisione)}{"" if mostra_prezzi else "-solo-totale"}.pdf'
    response['Content-Disposition'] = f'inline; filename="{filename}"'
    return response


@login_required
def preventivo_excel(request, pk):
    preventivo = get_object_or_404(
        Preventivo.objects.prefetch_related('sezioni__voci'), pk=pk,
    )
    sezioni = preventivo.sezioni_conteggiate
    voci = [voce for sezione in sezioni for voce in sezione.voci.all()]
    rettifiche = [sezione for sezione in sezioni if sezione.rettifica]
    con_sconto = any(voce.prezzo_scontato is not None for voce in voci)

    wb = Workbook()
    ws = wb.active
    ws.title = 'Preventivo'
    bold = Font(bold=True)
    eur = '#,##0.00'

    intestazioni = ['Descrizione', 'Quantità']
    if con_sconto:
        intestazioni.append('Prezzo non scontato')
    intestazioni += ['Prezzo', 'Totale']
    ws.append(intestazioni)
    for cell in ws[1]:
        cell.font = bold

    for voce in voci:
        riga = [voce.descrizione, voce.quantita]
        if con_sconto:
            riga.append(voce.prezzo_unitario if voce.prezzo_scontato is not None else None)
        riga += [voce.prezzo_effettivo, voce.totale_riga]
        ws.append(riga)
        for cell in ws[ws.max_row][1:]:
            cell.number_format = eur
        ws.cell(row=ws.max_row, column=2).number_format = '#,##0.##'

    # Accordi col cliente: una riga per sezione, così le righe sommano al totale.
    for sezione in rettifiche:
        ws.append([f'Accordo con il cliente – {sezione.titolo}'] + [''] * (len(intestazioni) - 2) + [sezione.rettifica])
        ws.cell(row=ws.max_row, column=len(intestazioni)).number_format = eur
        ws.cell(row=ws.max_row, column=1).font = Font(italic=True)

    totale = [''] * (len(intestazioni) - 2) + ['TOTALE', preventivo.totale]
    ws.append(totale)
    for cell in ws[ws.max_row]:
        cell.font = bold
    ws.cell(row=ws.max_row, column=len(intestazioni)).number_format = eur

    ws.column_dimensions['A'].width = 70
    for i in range(2, len(intestazioni) + 1):
        ws.column_dimensions[chr(64 + i)].width = 20 if con_sconto and i == 3 else 14
    for row in ws.iter_rows(min_row=2):
        row[0].alignment = Alignment(wrap_text=True, vertical='top')

    buffer = BytesIO()
    wb.save(buffer)
    response = HttpResponse(
        buffer.getvalue(),
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    )
    filename = f'preventivo-{slugify(preventivo.numero)}-rev{slugify(preventivo.revisione)}.xlsx'
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response


class AllegatoCreateView(LoginRequiredMixin, CreateView):
    model = AllegatoPreventivo
    form_class = AllegatoPreventivoForm
    template_name = 'preventivi/allegato_form.html'

    def get_preventivo(self):
        return get_object_or_404(Preventivo, pk=self.kwargs['preventivo_pk'])

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['preventivo'] = self.get_preventivo()
        return context

    def form_valid(self, form):
        form.instance.preventivo = self.get_preventivo()
        form.instance.caricato_da = self.request.user
        form.instance.nome_originale = Path(form.cleaned_data['file'].name).name[:255]
        messages.success(self.request, 'Allegato caricato.')
        return super().form_valid(form)

    def get_success_url(self):
        return reverse('preventivo-detail', args=[self.object.preventivo_id]) + '#allegati'


class AllegatoDeleteView(LoginRequiredMixin, DeleteView):
    model = AllegatoPreventivo
    template_name = 'preventivi/allegato_confirm_delete.html'

    def get_success_url(self):
        return reverse('preventivo-detail', args=[self.object.preventivo_id]) + '#allegati'


_CONTENT_TYPES = {
    '.pdf': 'application/pdf',
    '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg',
    '.png': 'image/png', '.gif': 'image/gif', '.webp': 'image/webp',
}


@login_required
@xframe_options_sameorigin  # serve per l'anteprima PDF in iframe nella stessa pagina
def allegato_file(request, pk):
    allegato = get_object_or_404(AllegatoPreventivo, pk=pk)
    try:
        handle = allegato.file.open('rb')
    except FileNotFoundError:
        raise Http404('File non trovato')
    response = FileResponse(handle, content_type=_CONTENT_TYPES.get(allegato.estensione, 'application/octet-stream'))
    disposizione = 'attachment' if request.GET.get('download') else 'inline'
    nome = allegato.nome_originale or f'allegato-{allegato.pk}{allegato.estensione}'
    response['Content-Disposition'] = f'{disposizione}; filename="{slugify(Path(nome).stem)}{allegato.estensione}"'
    response['X-Content-Type-Options'] = 'nosniff'
    response['Cache-Control'] = 'private, no-store'
    return response


def _ultime_versioni(preventivi):
    """Un preventivo per ogni "pratica" (numero + cliente): la versione più recente."""
    ultime = {}
    for preventivo in sorted(preventivi, key=lambda p: (p.creato_il, p.pk)):
        ultime[(preventivo.numero, str(preventivo.cliente_id))] = preventivo
    return list(ultime.values())


@login_required
def dashboard(request):
    oggi = timezone.localdate()
    tutti = list(Preventivo.objects.prefetch_related('sezioni__voci'))
    pratiche = _attach_clienti(_ultime_versioni(tutti))  # solo l'ultima versione di ciascuno

    stati = []
    for valore, etichetta in Preventivo.Stato.choices:
        elenco = [p for p in pratiche if p.stato == valore]
        stati.append({
            'valore': valore, 'etichetta': etichetta, 'quanti': len(elenco),
            'totale': sum((p.totale for p in elenco), Decimal('0')),
        })
    per_stato = {s['valore']: s for s in stati}
    accettati = [p for p in pratiche if p.stato == 'accettato']
    rifiutati = per_stato['rifiutato']['quanti']
    tasso = round(100 * len(accettati) / (len(accettati) + rifiutati)) if (len(accettati) + rifiutati) else None

    # Margine sugli accettati: solo se il costo fornitore è completo.
    con_costo = [p for p in accettati if p.totale_fornitore and not p.costo_incompleto]
    margine = sum((p.margine for p in con_costo), Decimal('0'))
    ricavo_con_costo = sum((p.totale for p in con_costo), Decimal('0'))

    # Ultimi 12 mesi (per data del preventivo): valore preventivato e quota accettata.
    mesi = []
    anno, mese = oggi.year, oggi.month
    for _ in range(12):
        mesi.append((anno, mese))
        mese -= 1
        if mese == 0:
            anno, mese = anno - 1, 12
    mesi.reverse()
    per_mese = {m: {'totale': Decimal('0'), 'accettato': Decimal('0'), 'n': 0} for m in mesi}
    for p in pratiche:
        chiave = (p.data.year, p.data.month)
        if chiave in per_mese:
            per_mese[chiave]['totale'] += p.totale
            per_mese[chiave]['n'] += 1
            if p.stato == 'accettato':
                per_mese[chiave]['accettato'] += p.totale
    massimo = max((m['totale'] for m in per_mese.values()), default=Decimal('0')) or Decimal('1')
    nomi_mesi = ['gen', 'feb', 'mar', 'apr', 'mag', 'giu', 'lug', 'ago', 'set', 'ott', 'nov', 'dic']
    grafico = [{
        'etichetta': f'{nomi_mesi[m - 1]} {str(a)[2:]}', **per_mese[(a, m)],
        'altezza': float(per_mese[(a, m)]['totale'] / massimo * 100),
        'altezza_accettato': float(per_mese[(a, m)]['accettato'] / massimo * 100),
    } for a, m in mesi]

    clienti = {}
    for p in pratiche:
        riga = clienti.setdefault(str(p.cliente_id), {
            'nome': p.cliente.ragione_sociale, 'n': 0, 'totale': Decimal('0'), 'accettato': Decimal('0'),
        })
        riga['n'] += 1
        riga['totale'] += p.totale
        if p.stato == 'accettato':
            riga['accettato'] += p.totale
    top_clienti = sorted(clienti.values(), key=lambda r: (r['accettato'], r['totale']), reverse=True)[:8]

    # Una torta per progetto: accettati / rifiutati / ancora aperti, sul totale dei preventivi.
    progetti = {}
    for p in pratiche:
        riga = progetti.setdefault(p.progetto or 'Senza progetto', {
            'nome': p.progetto or 'Senza progetto', 'n': 0, 'accettati': 0, 'rifiutati': 0, 'aperti': 0,
            'totale': Decimal('0'), 'valore_accettato': Decimal('0'),
        })
        riga['n'] += 1
        riga['totale'] += p.totale
        if p.stato == 'accettato':
            riga['accettati'] += 1
            riga['valore_accettato'] += p.totale
        elif p.stato == 'rifiutato':
            riga['rifiutati'] += 1
        else:
            riga['aperti'] += 1
    torte = sorted(progetti.values(), key=lambda r: (-r['n'], r['nome'].lower()))
    for t in torte:
        t['p_acc'] = round(100 * t['accettati'] / t['n'], 2)
        t['p_acc_rif'] = round(100 * (t['accettati'] + t['rifiutati']) / t['n'], 2)

    da_seguire = sorted(
        (p for p in pratiche if p.stato == 'inviato' and (oggi - p.aggiornato_il.date()).days >= 14),
        key=lambda p: p.aggiornato_il,
    )
    for p in da_seguire:
        p.giorni_fermo = (oggi - p.aggiornato_il.date()).days

    return render(request, 'preventivi/dashboard.html', {
        'stati': stati,
        'pratiche_totali': len(pratiche),
        'versioni_totali': len(tutti),
        'valore_accettato': per_stato['accettato']['totale'],
        'valore_in_attesa': per_stato['inviato']['totale'],
        'tasso_accettazione': tasso,
        'margine': margine,
        'margine_percentuale': (margine / ricavo_con_costo * 100) if ricavo_con_costo else None,
        'margine_su': len(con_costo),
        'accettati_totale': len(accettati),
        'grafico': grafico,
        'top_clienti': top_clienti,
        'torte': torte,
        'da_seguire': da_seguire,
        'recenti': sorted(pratiche, key=lambda p: p.aggiornato_il, reverse=True)[:8],
    })
