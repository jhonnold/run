from typing import Protocol

from run_app.models import Proposal, ProposalRequest


class Proposer(Protocol):
    def propose(self, request: ProposalRequest) -> Proposal:
        """Ask Claude for a proposal.

        Raise `InvalidProposalError` when the answer does not fit the proposal schema.
        """
        ...
