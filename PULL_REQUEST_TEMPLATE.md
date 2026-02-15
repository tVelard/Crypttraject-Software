## Description

<!-- Decrivez les changements apportes -->

## Type de changement

- [ ] Correction de bug
- [ ] Nouvelle fonctionnalite
- [ ] Refactoring
- [ ] Mise a jour de dependances
- [ ] Configuration / CI/CD

## Checklist securite

- [ ] Aucun secret ou credential dans le code
- [ ] Les entrees utilisateur sont validees et sanitisees
- [ ] Les requetes SQL utilisent des requetes parametrees
- [ ] Les dependances ajoutees ont ete verifiees (pip-audit)
- [ ] Bandit ne remonte aucun finding HIGH
- [ ] Les logs ne contiennent pas de donnees sensibles
- [ ] Les permissions d'acces sont correctement configurees

## Tests

- [ ] Tests unitaires ajoutes/mis a jour
- [ ] Couverture >= 80%
- [ ] Tests de securite passes (pipeline verte)

## Notes pour le reviewer

<!-- Contexte supplementaire, points d'attention -->
