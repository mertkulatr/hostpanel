<?php

// Eklenti ilk kurulduğunda oluşturulan örnek içerik. Hepsi yönetim panelinden değiştirilebilir.
$b = fn ($type, $data) => ['type' => $type, 'data' => $data];

return [
    'home' => [
        $b('hero', [
            'badge' => 'Yeni: ücretsiz SSL ve günlük yedek',
            'title' => 'Web siteniz için hızlı ve güvenli hosting',
            'subtitle' => 'Dakikalar içinde sitenizi yayına alın. Kolay kontrol paneli, kurumsal e-posta ve otomatik yedekleme tüm paketlerde.',
            'primary_text' => 'Paketleri incele', 'primary_url' => '#paketler',
            'secondary_text' => 'Bize ulaşın', 'secondary_url' => '/sayfa/hakkimizda',
            'image' => null, 'style' => 'gradient',
        ]),
        $b('stats', ['items' => [
            ['value' => '%99,9', 'label' => 'Çalışma süresi'],
            ['value' => '7/24', 'label' => 'Destek'],
            ['value' => 'NVMe', 'label' => 'SSD disk'],
            ['value' => 'Ücretsiz', 'label' => 'SSL sertifikası'],
        ]]),
        $b('products', ['anchor' => 'paketler', 'title' => 'Hosting paketleri', 'subtitle' => 'İhtiyacınıza uygun paketi seçin, istediğiniz zaman yükseltin.',
            'category_id' => null, 'highlight' => null, 'button' => 'Hemen al']),
        $b('features', ['title' => 'Her pakette', 'subtitle' => 'Sitenizi yönetmek için ihtiyacınız olan her şey.', 'columns' => '3', 'items' => [
            ['icon' => 'shield-check-line', 'title' => 'Ücretsiz SSL', 'text' => "Let's Encrypt sertifikası otomatik kurulur ve yenilenir."],
            ['icon' => 'mail-line', 'title' => 'Kurumsal e-posta', 'text' => 'Alan adınızla e-posta hesapları, webmail ve spam koruması.'],
            ['icon' => 'save-3-line', 'title' => 'Otomatik yedek', 'text' => 'Sitenizin ve veritabanlarınızın yedeğini tek tıkla alın, geri yükleyin.'],
            ['icon' => 'dashboard-3-line', 'title' => 'Kolay panel', 'text' => 'Dosya yöneticisi, veritabanı, PHP ayarları ve WordPress tek panelde.'],
            ['icon' => 'flashlight-line', 'title' => 'Yüksek hız', 'text' => 'NVMe disk, güncel PHP sürümleri ve önbellek.'],
            ['icon' => 'customer-service-2-line', 'title' => 'Türkçe destek', 'text' => 'Sorularınız için destek talebi açın, hızlıca dönelim.'],
        ]]),
        $b('faq', ['title' => 'Sık sorulan sorular', 'items' => [
            ['q' => 'Siparişten sonra hesabım ne zaman açılır?', 'a' => 'Ödemeniz onaylandığı anda hesabınız otomatik açılır ve giriş bilgileri müşteri panelinizde görünür.'],
            ['q' => 'Havale / EFT ile ödeyebilir miyim?', 'a' => 'Evet. Faturada banka hesaplarımızı görürsünüz; ödeme bildirimi gönderdiğinizde kontrol edip onaylarız.'],
            ['q' => 'Paketimi sonradan yükseltebilir miyim?', 'a' => 'Evet, müşteri panelinden istediğiniz zaman daha büyük bir pakete geçebilirsiniz.'],
        ]]),
        $b('cta', ['title' => 'Sitenizi bugün yayına alın', 'text' => 'Paketinizi seçin, alan adınızı yazın, gerisini biz halledelim.',
            'button_text' => 'Paketleri gör', 'button_url' => '#paketler']),
    ],
    'dashboard' => [
        $b('notice', ['style' => 'info', 'text' => 'Hoş geldiniz! Hostinginizi yönetmek için hizmetinizin sayfasındaki "Hostpanel\'e giriş" düğmesini kullanın.', 'link_text' => null, 'link_url' => null]),
        $b('links', ['title' => 'Hızlı erişim', 'items' => [
            ['icon' => 'shopping-bag-3-line', 'title' => 'Yeni hizmet al', 'text' => 'Paketleri incele', 'url' => '/'],
            ['icon' => 'customer-service-2-line', 'title' => 'Destek talebi', 'text' => 'Bize yazın', 'url' => '/tickets/create'],
            ['icon' => 'file-list-3-line', 'title' => 'Faturalarım', 'text' => 'Ödemeler ve faturalar', 'url' => '/invoices'],
        ]]),
    ],
    'about' => [
        $b('hero', ['badge' => null, 'title' => 'Hakkımızda', 'subtitle' => 'Bu sayfayı yönetim panelinde Site düzenleyici > Sayfalar bölümünden değiştirebilirsiniz.',
            'primary_text' => null, 'primary_url' => null, 'secondary_text' => null, 'secondary_url' => null, 'image' => null, 'style' => 'plain']),
        $b('text', ['title' => null, 'content' => '<p>Firmanızı, ekibinizi ve iletişim bilgilerinizi burada anlatın.</p>']),
    ],
];
