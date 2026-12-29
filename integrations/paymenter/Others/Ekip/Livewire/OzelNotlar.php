<?php

namespace Paymenter\Extensions\Others\Ekip\Livewire;

use App\Admin\Resources\TicketResource;
use App\Models\Ticket;
use Illuminate\Support\Facades\Auth;
use Illuminate\Support\Str;
use Livewire\Attributes\Locked;
use Livewire\Component;
use Livewire\WithFileUploads;
use Paymenter\Extensions\Others\Ekip\Admin\Resources\TalepResource;
use Paymenter\Extensions\Others\Ekip\Ekip;
use Paymenter\Extensions\Others\Ekip\Models\Departman;
use Paymenter\Extensions\Others\Ekip\Models\OzelNot;
use Paymenter\Extensions\Others\Ekip\Models\Talep;

/** Müşteri destek talebinde yalnızca personelin gördüğü notlar + ilgili iç talepler. */
class OzelNotlar extends Component
{
    use WithFileUploads;

    /** İstemciden değiştirilemez: personel, açık olmayan bir talebin notlarını isteyemez. */
    #[Locked]
    public int $ticketId;

    public string $metin = '';

    public array $dosyalar = [];

    public array $yeniDosyalar = [];

    public ?int $duzenleId = null;

    public string $duzenMetin = '';

    public function mount(int $ticketId): void
    {
        abort_unless(Ekip::personelMi((int) Auth::id()), 403);
        $this->ticketId = $ticketId;
    }

    private function ticket(): ?Ticket
    {
        return Ticket::find($this->ticketId);
    }

    public function updatedYeniDosyalar(): void
    {
        $this->resetErrorBag('dosyalar');
        foreach ($this->yeniDosyalar as $f) {
            if ($h = Ekip::denetle($f)) {
                $this->addError('dosyalar', $h);
            } elseif (count($this->dosyalar) < 10) {
                $this->dosyalar[] = $f;
            }
        }
        $this->yeniDosyalar = [];
    }

    public function dosyaKaldir(int $i): void
    {
        unset($this->dosyalar[$i]);
        $this->dosyalar = array_values($this->dosyalar);
    }

    public function ekle(): void
    {
        $metin = trim($this->metin);
        $t = $this->ticket();
        if (!$t || ($metin === '' && !$this->dosyalar)) {
            $this->addError('metin', 'Not yazın.');

            return;
        }
        $n = OzelNot::create(['ticket_id' => $t->id, 'user_id' => Auth::id(), 'metin' => Str::limit($metin, 10000, '')]);
        $hatalar = Ekip::dosyalariKaydet($this->dosyalar, 'not', $n->id);
        $alicilar = $t->assigned_to ? [$t->assigned_to] : [];
        if ($d = Departman::where('ad', (string) $t->department)->first()) {
            $alicilar = array_merge($alicilar, $d->uyeler()->pluck('user_id')->all());
        }
        Ekip::bildir($alicilar, 'not', Auth::user()->name . ' özel not ekledi: #' . $t->id . ' ' . Str::limit($t->subject, 60),
            Str::limit($metin, 160), TicketResource::getUrl('edit', ['record' => $t]) . '#ozel-notlar', 'not:' . $t->id);
        $this->reset(['metin', 'dosyalar']);
        foreach ($hatalar as $h) {
            $this->addError('dosyalar', $h);
        }
    }

    public function duzenle(int $id): void
    {
        $n = OzelNot::where('ticket_id', $this->ticketId)->where('user_id', Auth::id())->find($id);
        if ($n) {
            $this->duzenleId = $n->id;
            $this->duzenMetin = $n->metin;
        }
    }

    public function kaydet(): void
    {
        $n = OzelNot::where('ticket_id', $this->ticketId)->where('user_id', Auth::id())->find($this->duzenleId);
        if ($n && trim($this->duzenMetin) !== '') {
            $n->update(['metin' => Str::limit(trim($this->duzenMetin), 10000, '')]);
        }
        $this->duzenleId = null;
    }

    public function sabitle(int $id): void
    {
        $n = OzelNot::where('ticket_id', $this->ticketId)->find($id);
        $n?->update(['sabit' => !$n->sabit]);
    }

    public function sil(int $id): void
    {
        $n = OzelNot::where('ticket_id', $this->ticketId)->find($id);
        if ($n && ($n->user_id === (int) Auth::id() || Ekip::yetkili('admin.tickets.delete'))) {
            $n->ekler()->get()->each->delete();
            $n->delete();
        }
    }

    public function render()
    {
        return view('ekip::ozel-notlar', [
            'notlar' => OzelNot::where('ticket_id', $this->ticketId)->with(['user.role', 'ekler'])->orderByDesc('sabit')->orderByDesc('id')->get(),
            'talepler' => Talep::where('ticket_id', $this->ticketId)->with('departmanlar')->orderByDesc('id')->get(),
            'uid' => (int) Auth::id(),
            'silebilir' => Ekip::yetkili('admin.tickets.delete'),
        ]);
    }
}
