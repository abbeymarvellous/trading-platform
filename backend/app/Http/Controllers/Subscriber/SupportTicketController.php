<?php

namespace App\Http\Controllers\Subscriber;

use App\Enums\SenderType;
use App\Http\Controllers\Controller;
use App\Http\Requests\Subscriber\StoreSupportTicketMessageRequest;
use App\Http\Requests\Subscriber\StoreSupportTicketRequest;
use App\Http\Resources\SupportTicketResource;
use App\Models\Subscriber;
use App\Models\SupportTicket;
use Illuminate\Http\JsonResponse;
use Illuminate\Http\Request;

class SupportTicketController extends Controller
{
    public function index(Request $request): JsonResponse
    {
        /** @var Subscriber $subscriber */
        $subscriber = $request->user('subscriber');

        $tickets = $subscriber->supportTickets()->latest()->paginate(25);

        return SupportTicketResource::collection($tickets)->response();
    }

    public function store(StoreSupportTicketRequest $request): JsonResponse
    {
        /** @var Subscriber $subscriber */
        $subscriber = $request->user('subscriber');

        $ticket = $subscriber->supportTickets()->create([
            'subject' => $request->string('subject')->value(),
            'status' => 'open',
        ]);

        $ticket->messages()->create([
            'sender_type' => SenderType::Subscriber->value,
            'message' => $request->string('message')->value(),
        ]);

        return (new SupportTicketResource($ticket->load('messages')))->response()->setStatusCode(201);
    }

    public function show(Request $request, SupportTicket $supportTicket): JsonResponse
    {
        /** @var Subscriber $subscriber */
        $subscriber = $request->user('subscriber');

        if ($supportTicket->subscriber_id !== $subscriber->id) {
            return response()->json(['message' => 'Not found.'], 404);
        }

        return (new SupportTicketResource($supportTicket->load('messages')))->response();
    }

    public function storeMessage(StoreSupportTicketMessageRequest $request, SupportTicket $supportTicket): JsonResponse
    {
        /** @var Subscriber $subscriber */
        $subscriber = $request->user('subscriber');

        if ($supportTicket->subscriber_id !== $subscriber->id) {
            return response()->json(['message' => 'Not found.'], 404);
        }

        $supportTicket->messages()->create([
            'sender_type' => SenderType::Subscriber->value,
            'message' => $request->string('message')->value(),
        ]);

        return (new SupportTicketResource($supportTicket->load('messages')))->response()->setStatusCode(201);
    }
}
