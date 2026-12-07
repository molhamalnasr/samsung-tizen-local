# Future Hardware Expansion: `samsung-tizen-local`

Related: [Project README](../README.md) | [Known Limitations](./LIMITATIONS.md) | [Protocol Spec](./PROTOCOL.md)

These optional items depend on additional Samsung hardware generations outside the current living-room setup (`GQ55Q70RGTXZG` Tizen 5.0 TV + `HW-Q810GD` soundbar) and are tracked here separately to keep the main plan focused on active and completed milestones.

- [ ] **Future Samsung TVs (Tizen 6–9+ on `:1516`):** Add and verify TV profiles and HTTPS `:1516` IP Control / Tizen Agent behaviors as newer Samsung TV generations (2020+) become available for testing.
- [ ] **Legacy Samsung WAM Soundbars (`:56001` HTTP XML `/UIC`):** Add an optional adapter for pre-2019/2020 Wireless Audio Multiroom (WAM) soundbars and speakers that do not expose `:1516` IP Control when matching hardware is available for verification.
