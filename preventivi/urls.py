from django.urls import path

from . import views

urlpatterns = [
    path('dashboard/', views.dashboard, name='dashboard'),
    path('', views.PreventivoListView.as_view(), name='quote-list'),
    path('preventivi/nuovo/', views.PreventivoCreateView.as_view(), name='preventivo-create'),
    path('preventivi/<int:pk>/', views.PreventivoDetailView.as_view(), name='preventivo-detail'),
    path('preventivi/<int:pk>/modifica/', views.PreventivoUpdateView.as_view(), name='preventivo-update'),
    path('preventivi/<int:pk>/elimina/', views.PreventivoDeleteView.as_view(), name='preventivo-delete'),
    path('preventivi/<int:pk>/duplica/', views.preventivo_duplica, name='preventivo-duplica'),
    path('preventivi/<int:pk>/nuova-versione/', views.preventivo_nuova_versione, name='preventivo-nuova-versione'),
    path('preventivi/<int:pk>/stato/', views.preventivo_cambia_stato, name='preventivo-cambia-stato'),
    path('preventivi/<int:pk>/pdf/', views.preventivo_pdf, name='preventivo-pdf'),
    path('preventivi/<int:pk>/excel/', views.preventivo_excel, name='preventivo-excel'),

    path('preventivi/<int:preventivo_pk>/allegati/nuovo/', views.AllegatoCreateView.as_view(), name='allegato-create'),
    path('allegati/<int:pk>/file/', views.allegato_file, name='allegato-file'),
    path('allegati/<int:pk>/elimina/', views.AllegatoDeleteView.as_view(), name='allegato-delete'),

    path('preventivi/<int:preventivo_pk>/sezioni/nuova/', views.SezionePreventivoCreateView.as_view(), name='sezione-create'),
    path('sezioni/<int:pk>/modifica/', views.SezionePreventivoUpdateView.as_view(), name='sezione-update'),
    path('sezioni/<int:pk>/prezzi-pdf/', views.sezione_toggle_prezzi_pdf, name='sezione-toggle-prezzi-pdf'),
    path('sezioni/<int:pk>/attiva/', views.sezione_toggle_attiva, name='sezione-toggle-attiva'),
    path('sezioni/<int:pk>/totale-confermato/', views.sezione_set_totale_confermato, name='sezione-totale-confermato'),
    path('sezioni/<int:pk>/conferma/', views.sezione_toggle_confermata, name='sezione-toggle-confermata'),
    path('sezioni/<int:pk>/elimina/', views.SezionePreventivoDeleteView.as_view(), name='sezione-delete'),

    path('sezioni/<int:sezione_pk>/voci/nuova/', views.VoceProventivoCreateView.as_view(), name='voce-create'),
    path('voci/<int:pk>/modifica/', views.VoceProventivoUpdateView.as_view(), name='voce-update'),
    path('voci/<int:pk>/elimina/', views.VoceProventivoDeleteView.as_view(), name='voce-delete'),
    path('voci/<int:pk>/duplica/', views.voce_duplica, name='voce-duplica'),
    path('voci/<int:pk>/evidenza/', views.voce_toggle_evidenza, name='voce-toggle-evidenza'),
    path('voci/<int:pk>/salva-catalogo/', views.voce_save_to_catalog, name='voce-save-to-catalog'),

    path('catalogo/', views.ProdottoListView.as_view(), name='prodotto-list'),
    path('catalogo/nuovo/', views.ProdottoCreateView.as_view(), name='prodotto-create'),
    path('catalogo/<int:pk>/modifica/', views.ProdottoUpdateView.as_view(), name='prodotto-update'),
    path('catalogo/<int:pk>/elimina/', views.ProdottoDeleteView.as_view(), name='prodotto-delete'),
    path('catalogo/<int:pk>/duplica/', views.prodotto_duplica, name='prodotto-duplica'),

    path('impostazioni/', views.ImpostazioniView.as_view(), name='impostazioni'),
    path('impostazioni/categorie/nuova/', views.CategoriaProdottoCreateView.as_view(), name='categoria-create'),
    path('impostazioni/categorie/<int:pk>/modifica/', views.CategoriaProdottoUpdateView.as_view(), name='categoria-update'),
    path('impostazioni/categorie/<int:pk>/elimina/', views.CategoriaProdottoDeleteView.as_view(), name='categoria-delete'),
]
