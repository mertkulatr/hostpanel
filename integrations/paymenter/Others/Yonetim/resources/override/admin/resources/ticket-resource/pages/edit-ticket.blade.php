<x-filament-panels::page>
    <div class="md:grid grid-cols-4 flex flex-col gap-4" wire:poll.10s>
        <div class="md:col-span-3">
            <div class="flex flex-col gap-4 max-h-[60vh] overflow-y-auto sm:pr-4">
                @foreach ($this->record->messages()->with(['user', 'ticketMailLog', 'attachments'])->get() as $index => $message)
                    <div
                        class="border border-gray-100 dark:border-gray-600 p-4 rounded-lg w-full max-w-full sm:max-w-[85%] {{ $message->user_id === $this->record->user_id ? 'ml-auto' : 'mr-auto' }}"
                        @if ($loop->last) x-data x-init="$el.scrollIntoView()" @endif>
                        <div class="flex justify-between gap-4">
                            <div class="flex items-center gap-4">
                                <x-filament-panels::avatar.user
                                    :user="$message->user"
                                    class="size-7 shrink-0 rounded-full block"
                                />
                                <div class="flex flex-col">
                                    <div class="flex gap-3 items-center">

                                        <a class="text-lg font-semibold hover:underline"
                                        href="{{ App\Admin\Resources\UserResource::getUrl('edit', ['record' => $message->user]) }}">
                                        {{ $message->user->name }}
                                    </a>
                                </div>
                                <div class="flex gap-1">
                                    <p class="text-sm text-gray-500">
                                        {{ $message->created_at->diffForHumans() }}
                                    </p>
                                    @if($message->ticketMailLog)
                                        <x-filament::modal width="4xl">
                                            <x-slot name="trigger">
                                                <span class="text-sm text-gray-500 cursor-pointer hover:underline">
                                                    — E-postadan aktarıldı 
                                                </span>
                                            </x-slot>
                                            <x-slot name="heading">
                                                {{ $message->ticketMailLog->subject }}
                                            </x-slot>
                                            {!! Str::markdown(e($message->ticketMailLog->body), [
                                                'allow_unsafe_links' => false,
                                                'renderer' => [
                                                    'soft_break' => "<br>"
                                                ]
                                            ]) !!}
                                        </x-filament::modal>
                                    @endif
                                </div>
                            </div>
                        </div>
                        <div>
                            @can('delete', $message)
                            <button wire:click="deleteMessage({{ $message->id }})"
                                class="dark:text-danger-300 text-danger-600 p-0">
                                Sil
                            </button>
                            @endcan
                        </div>
                    </div>
                    <div class="mt-2 prose dark:prose-invert break-words overflow-x-auto max-w-full">
                        {!! Str::markdown($message->message, [
                            'html_input' => 'escape',
                            'allow_unsafe_links' => false,
                            'renderer' => [
                                'soft_break' => "<br>"
                            ]
                        ]) !!}
                    </div>
                    @include('yonetim::ekler', ['attachments' => $message->attachments])
                </div>
                @endforeach
            </div>
            <form wire:submit="send">
                <div class="mt-4 mb-4">
                    {{ $this->form }}
                </div>
                <div class="flex flex-wrap gap-2 justify-end">
                    @if ($this->closeTicket->isVisible())
                        {{ $this->closeTicket }}
                    @endif
                    
                    <x-filament::button type="submit" wire:target="send">
                        Mesaj gönder
                    </x-filament::button>
                </div>
            </form>
        </div>

        <div class="md:order-last order-first w-full col-span-3 sm:col-auto">{{ $this->infolist }}</div>

    </div>
    @include('yonetim::ek-onizleme')
</x-filament-panels::page>
