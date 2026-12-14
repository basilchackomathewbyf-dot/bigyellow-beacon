# Beacon Agent Demo — Teams bot

Beacon posts each new proposal into the **Beacon Agent Demo** group chat as an Adaptive Card. Agree, Disagree, Something else, and Generate again use the same review actions as the Beacon Dashboard. A typed reply such as `@Beacon regenerate BCN-PACI-0035 with a shorter lesson` does the same thing.

The Workflow webhook URL and the bot password stay in `server/shore/.env` or in Beacon Dashboard Settings. Do not commit them.

## 1. Workflow webhook (outbound)

In the Beacon Agent Demo chat:

1. Open **Workflows**.
2. Create **Post to a chat when a webhook request is received**.
3. Choose the chat **Beacon Agent Demo**.
4. Copy the https URL (`logic.azure.com` or `webhook.office.com`).
5. In Beacon Dashboard **Settings**, choose Teams, paste the URL, and save.

Beacon posts the proposal card to that URL when a new proposal is ready and Teams is the notification channel. Closing a review, continuing it, and the same actions taken on the agent screen in Beacon Dashboard are posted back into the chat as a message. A new draft also posts the revised card. Replies are cards too. A plain text body is dropped by this Workflow, so it never shows in the chat.

The card lists the vessel, report, decision, and lesson as separate lines. Do and Don't are bullet lists. The session id is not shown. A photo is included only when Teams can download it (https). A photo that lives on this laptop stays on the agent session in Beacon Dashboard.

## 2. Azure Bot (replies and button clicks)

A Workflow webhook cannot receive button clicks. Register a bot so Teams can call shore-api.

1. In Azure, create an **Azure Bot**. Set the messaging endpoint to:

   `https://<your-public-shore-host>/api/v1/channels/teams/bot`

2. Enable the **Microsoft Teams** channel.
3. Create a client secret. Put these in `server/shore/.env` (never in git):

   ```
   TEAMS_BOT_APP_ID=
   TEAMS_BOT_APP_PASSWORD=
   SHORE_PUBLIC_URL=https://<your-public-shore-host>
   ```

4. Restart shore-api.

`SHORE_PUBLIC_URL` must be `https://…`. Teams will not open an `http://localhost` button. With that address set, Agree, Disagree, Something else, and Generate again open a signed Beacon link, the review runs, and the result card is posted back into Beacon Agent Demo. The same link is applied once. Without it, the buttons are ready for the bot, and a Workflow card cannot send the click back to this laptop.

Localhost cannot receive Teams traffic. Expose shore-api with a tunnel or the deployed host, then set that origin as the messaging endpoint.

## 3. Install the bot in Beacon Agent Demo

1. Replace `BOT_APP_ID` in `manifest.json` with `TEAMS_BOT_APP_ID`.
2. Zip `manifest.json`, `color.png`, and `outline.png` (add your own 192px and 32px icons).
3. In Teams, **Apps → Manage your apps → Upload a custom app**.
4. Add the app to the **Beacon Agent Demo** group chat.
5. Send `@Beacon hello` once. Beacon stores that conversation and can reply there.

## What a reviewer can do

The sender must be a shore reviewer. Teams must include the reviewer's email or user principal name. Anyone else gets a refusal and no ticket change.

| In Teams | Result |
| --- | --- |
| Agree | Applies the proposal. The lesson stays a draft. |
| Disagree | Drops the proposal. The ticket stays as it is. |
| Something else | Asks what should change, then drafts a new proposal. |
| Generate again | Drafts a new proposal and posts it in the chat. |
| `@Beacon regenerate BCN-PACI-0035 with a shorter lesson` | Same as Something else, tied to that ticket. |

A repeated click of the same card action is ignored. The agent session thread shows **via Teams** or **via Beacon Dashboard**.
