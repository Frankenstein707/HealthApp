document.addEventListener('DOMContentLoaded', function() {
    
    // 1. SELECT ALL LOGIC
    const selectAll = document.getElementById('select-all');
    if (selectAll) {
        selectAll.addEventListener('change', function() {
            let checkboxes = document.querySelectorAll('.history-checkbox');
            checkboxes.forEach(checkbox => {
                checkbox.checked = this.checked;
            });
        });
    }

    // 2. VIEW FULL ANSWER MODAL
    document.addEventListener('click', function(e) {
        const btn = e.target.closest('.view-btn');
        if (btn) {
            const question = btn.getAttribute('data-question');
            const answer = btn.getAttribute('data-answer');
            const sources = btn.getAttribute('data-sources');

            // Fill Modal
            document.getElementById('viewQuestionText').textContent = "Q: " + question;
            document.getElementById('viewAnswerContent').textContent = answer;
            document.getElementById('viewSourcesContent').textContent = sources;

            // SHOW MODAL (FIXED: Uses getOrCreateInstance)
            const viewModalEl = document.getElementById('viewModal');
            const viewModal = bootstrap.Modal.getOrCreateInstance(viewModalEl);
            viewModal.show();
        }
    });

    // 3. EDIT ANSWER MODAL
    document.addEventListener('click', function(e) {
        const btn = e.target.closest('.edit-btn');
        if (btn) {
            const id = btn.getAttribute('data-id');
            const oldText = btn.getAttribute('data-text');
            
            const textArea = document.getElementById('editAnswerText');
            const form = document.getElementById('editForm');
            
            textArea.value = oldText;
            form.action = "/edit_answer/" + id;
            
            // SHOW MODAL (FIXED: Uses getOrCreateInstance)
            const editModalEl = document.getElementById('editModal');
            const editModal = bootstrap.Modal.getOrCreateInstance(editModalEl);
            editModal.show();
        }
    });
});

// 4. DOWNLOAD EXCEL LOGIC (Global Function)
function submitDownload() {
    const checkboxes = document.querySelectorAll('.history-checkbox:checked');
    if (checkboxes.length === 0) {
        alert("Please select at least one item to download.");
        return;
    }

    const hiddenContainer = document.getElementById('hiddenInputs');
    hiddenContainer.innerHTML = ''; 

    checkboxes.forEach(cb => {
        const input = document.createElement('input');
        input.type = 'hidden';
        input.name = 'selected_ids';
        input.value = cb.value;
        hiddenContainer.appendChild(input);
    });

    document.getElementById('downloadForm').submit();
}
